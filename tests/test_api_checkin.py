"""检票接口测试:查询、核验、授权、时间窗、重复核验与爽约标记。"""

from __future__ import annotations

import sqlite3
from datetime import timedelta

from flask.testing import FlaskClient
from service_helpers import T0, iso
from test_api_auth import XHR, actor, login, make_user, setup_event

from app.repositories import checkin_assignments as assignment_repo
from app.services.event_service import EventService


def _confirmed_ticket(client: FlaskClient, ids: dict[str, int], key: str = "t1") -> dict:
    """以当前登录用户报名并确认,返回票券载荷。"""
    created = client.post(
        "/api/registrations",
        json={
            "session_id": ids["session_id"],
            "ticket_type_id": ids["ticket_type_id"],
            "idempotency_key": key,
        },
        headers=XHR,
    )
    registration_id = created.get_json()["data"]["registration"]["id"]
    client.post(f"/api/registrations/{registration_id}/confirm", headers=XHR)
    return client.get("/api/tickets/mine").get_json()["data"]["items"][0]


def _assign(conn: sqlite3.Connection, username: str, session_id: int) -> int:
    """给检票员分配场次,返回其 user_id。"""
    user_id = make_user(conn, username, "INSPECTOR")
    assignment_repo.assign(conn, user_id, session_id)
    return user_id


def _prepare(client: FlaskClient, conn: sqlite3.Connection) -> tuple[dict[str, int], dict]:
    """造好已发布活动、已确认票与已分配场次的检票员。"""
    ids = setup_event(conn, quota=2)
    make_user(conn, "alice")
    _assign(conn, "staff01", ids["session_id"])
    login(client, "alice")
    ticket = _confirmed_ticket(client, ids)
    client.post("/api/auth/logout", headers=XHR)
    return ids, ticket


def test_lookup_requires_login(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """未登录查询票状态返回 401。"""
    setup_event(conn, quota=1)
    response = client.get("/api/checkin/lookup?ticket_no=EVT-1-000001")
    assert response.status_code == 401
    assert response.get_json()["error"]["code"] == "UNAUTHORIZED"


def test_lookup_requires_inspector_role(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """普通用户调用检票接口返回 403。"""
    setup_event(conn, quota=1)
    make_user(conn, "alice")
    login(client, "alice")
    response = client.get("/api/checkin/lookup?ticket_no=EVT-1-000001")
    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "FORBIDDEN"


def test_lookup_unknown_ticket_returns_result(
    client: FlaskClient,
    conn: sqlite3.Connection,
) -> None:
    """票号不存在时仍返回 200,result 为 NOT_FOUND。"""
    _prepare(client, conn)
    login(client, "staff01")
    response = client.get("/api/checkin/lookup?ticket_no=EVT-404")
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["result"] == "NOT_FOUND"
    assert data["message"]


def test_lookup_without_assignment_reports_not_authorized(
    client: FlaskClient,
    conn: sqlite3.Connection,
) -> None:
    """未分配场次的检票员查询得到 NOT_AUTHORIZED(200)。"""
    ids, ticket = _prepare(client, conn)
    make_user(conn, "staff02", "INSPECTOR")
    login(client, "staff02")
    data = client.get(f"/api/checkin/lookup?ticket_no={ticket['ticket_no']}").get_json()["data"]
    assert data["result"] == "NOT_AUTHORIZED"
    assert ids["session_id"]
    assert "session" not in data, "未授权响应不应泄露场次与报名详情"


def test_verify_success_then_duplicate(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """核验成功返回 OK 与核验记录,重复核验返回 ALREADY_CHECKED_IN。"""
    _ids, ticket = _prepare(client, conn)
    login(client, "staff01")
    first = client.post("/api/checkin/verify", json={"ticket_no": ticket["ticket_no"]}, headers=XHR)
    assert first.status_code == 200
    data = first.get_json()["data"]
    assert data["result"] == "OK"
    assert data["checkin"]["id"]
    assert data["ticket"]["status"] == "USED"
    second = client.post(
        "/api/checkin/verify",
        json={"ticket_no": ticket["ticket_no"]},
        headers=XHR,
    )
    assert second.status_code == 200
    assert second.get_json()["data"]["result"] == "ALREADY_CHECKED_IN"
    row = conn.execute(
        "SELECT action FROM operation_logs WHERE action = 'CHECKIN_VERIFY'"
    ).fetchone()
    assert row is not None


def test_verify_wrong_session(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """传入不一致的 session_id 时返回 WRONG_SESSION。"""
    _ids, ticket = _prepare(client, conn)
    login(client, "staff01")
    response = client.post(
        "/api/checkin/verify",
        json={"ticket_no": ticket["ticket_no"], "session_id": 9999},
        headers=XHR,
    )
    assert response.get_json()["data"]["result"] == "WRONG_SESSION"


def test_verify_not_confirmed(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """已取消报名的票(仍存在但状态非 CONFIRMED)返回 NOT_CONFIRMED。"""
    ids, ticket = _prepare(client, conn)
    login(client, "alice")
    registration_id = client.get("/api/registrations/mine").get_json()["data"]["items"][0]["id"]
    client.post(f"/api/registrations/{registration_id}/cancel", headers=XHR)
    client.post("/api/auth/logout", headers=XHR)
    login(client, "staff01")
    response = client.post(
        "/api/checkin/verify",
        json={"ticket_no": ticket["ticket_no"]},
        headers=XHR,
    )
    assert response.get_json()["data"]["result"] == "NOT_CONFIRMED"
    assert ids["session_id"]


def test_verify_out_of_window(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """不在检票时间窗内返回 OUT_OF_WINDOW。"""
    ids, ticket = _prepare(client, conn)
    conn.execute(
        "UPDATE sessions SET checkin_start = ?, checkin_end = ? WHERE id = ?",
        (
            iso(T0 + timedelta(hours=2)),
            iso(T0 + timedelta(hours=4)),
            ids["session_id"],
        ),
    )
    login(client, "staff01")
    response = client.post(
        "/api/checkin/verify",
        json={"ticket_no": ticket["ticket_no"]},
        headers=XHR,
    )
    assert response.get_json()["data"]["result"] == "OUT_OF_WINDOW"


def test_verify_not_authorized_is_403(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """未分配场次的检票员核验返回 403。"""
    _ids, ticket = _prepare(client, conn)
    make_user(conn, "staff02", "INSPECTOR")
    login(client, "staff02")
    response = client.post(
        "/api/checkin/verify",
        json={"ticket_no": ticket["ticket_no"]},
        headers=XHR,
    )
    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "FORBIDDEN"


def test_verify_missing_ticket_no(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """缺少票号返回 400。"""
    _prepare(client, conn)
    login(client, "staff01")
    response = client.post("/api/checkin/verify", json={}, headers=XHR)
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "VALIDATION_ERROR"


def test_verify_cancelled_event(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """活动取消后核验返回 EVENT_CANCELLED。"""
    ids, ticket = _prepare(client, conn)
    organizer = actor(ids["organizer_id"], "ORGANIZER")
    EventService(conn).cancel(organizer, ids["event_id"], "天气原因")
    login(client, "staff01")
    response = client.post(
        "/api/checkin/verify",
        json={"ticket_no": ticket["ticket_no"]},
        headers=XHR,
    )
    assert response.get_json()["data"]["result"] == "EVENT_CANCELLED"


def test_recent_lists_authorized_checkins(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """最近核验记录只含已授权场次,并带操作人名称。"""
    _ids, ticket = _prepare(client, conn)
    login(client, "staff01")
    client.post("/api/checkin/verify", json={"ticket_no": ticket["ticket_no"]}, headers=XHR)
    items = client.get("/api/checkin/recent").get_json()["data"]["items"]
    assert items[0]["ticket_no"] == ticket["ticket_no"]
    assert items[0]["result"] == "OK"
    assert items[0]["operator_name"]
    assert items[0]["event_title"] == "拾光音乐会"


def test_no_show_marks_overdue_tickets(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """管理员可把过窗未核验的票标记为爽约。"""
    ids, _ticket = _prepare(client, conn)
    conn.execute(
        "UPDATE sessions SET checkin_end = ? WHERE id = ?",
        (iso(T0 - timedelta(minutes=5)), ids["session_id"]),
    )
    make_user(conn, "admin1", "ADMIN")
    login(client, "admin1")
    response = client.post("/api/checkin/no-show", headers=XHR)
    assert response.status_code == 200
    assert response.get_json()["data"]["marked"] == 1


def test_no_show_requires_admin(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """普通用户不能触发爽约标记。"""
    _ids, _ticket = _prepare(client, conn)
    login(client, "staff01")
    response = client.post("/api/checkin/no-show", headers=XHR)
    assert response.status_code == 403
