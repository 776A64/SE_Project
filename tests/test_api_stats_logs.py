"""统计、CSV 导出、操作日志与健康检查接口测试。"""

from __future__ import annotations

import sqlite3

from flask.testing import FlaskClient
from test_api_auth import XHR, login, make_user, setup_event

BOM = b"\xef\xbb\xbf"


def _prepare_confirmed(client: FlaskClient, conn: sqlite3.Connection) -> dict[str, int]:
    """造一个已发布活动并让 alice 报名确认,返回各 id。"""
    ids = setup_event(conn, quota=2)
    make_user(conn, "alice")
    login(client, "alice")
    registration = client.post(
        "/api/registrations",
        json={
            "session_id": ids["session_id"],
            "ticket_type_id": ids["ticket_type_id"],
            "idempotency_key": "stats",
        },
        headers=XHR,
    ).get_json()["data"]["registration"]
    client.post(f"/api/registrations/{registration['id']}/confirm", headers=XHR)
    client.post("/api/auth/logout", headers=XHR)
    return ids


def test_stats_requires_login(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """未登录访问统计返回 401。"""
    ids = setup_event(conn, quota=1)
    response = client.get(f"/api/events/{ids['event_id']}/stats")
    assert response.status_code == 401
    assert response.get_json()["error"]["code"] == "UNAUTHORIZED"


def test_stats_forbidden_for_participant(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """普通参与者访问统计返回 403。"""
    ids = setup_event(conn, quota=1)
    make_user(conn, "alice")
    login(client, "alice")
    response = client.get(f"/api/events/{ids['event_id']}/stats")
    assert response.status_code == 403


def test_stats_forbidden_for_other_organizer(
    client: FlaskClient,
    conn: sqlite3.Connection,
) -> None:
    """非属主主办方访问他人活动统计返回 403。"""
    ids = setup_event(conn, quota=1)
    make_user(conn, "org2", "ORGANIZER")
    login(client, "org2")
    response = client.get(f"/api/events/{ids['event_id']}/stats")
    assert response.status_code == 403
    assert response.get_json()["error"]["message"]


def test_stats_owner_payload(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """属主拿到统计总览的完整结构。"""
    ids = _prepare_confirmed(client, conn)
    login(client, "org1")
    response = client.get(f"/api/events/{ids['event_id']}/stats")
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["event"]["id"] == ids["event_id"]
    assert data["sessions"][0]["ticket_types"]
    assert data["ticket_types"][0]["quota"] == 2
    summary = data["summary"]
    assert summary["registrations"] == 1
    assert summary["confirmed"] == 1
    assert summary["reserved"] == 1
    assert isinstance(summary["checkin_rate"], (int, float))
    assert len(data["trend"]) == 14
    assert data["by_type"]


def test_export_csv_has_bom_and_writes_audit(
    client: FlaskClient,
    conn: sqlite3.Connection,
) -> None:
    """导出返回带 BOM 的 CSV 附件,并写入 EXPORT_CSV 审计。"""
    ids = _prepare_confirmed(client, conn)
    login(client, "org1")
    response = client.get(f"/api/events/{ids['event_id']}/export.csv")
    assert response.status_code == 200
    assert response.data.startswith(BOM)
    body = response.data.decode("utf-8-sig")
    assert body.splitlines()[0].startswith("报名号,活动,场次")
    assert "alice" in body
    assert "attachment" in response.headers["Content-Disposition"]
    row = conn.execute(
        "SELECT action, object_type, detail FROM operation_logs WHERE action = 'EXPORT_CSV'"
    ).fetchone()
    assert row is not None
    assert row["object_type"] == "EVENT"
    assert "导出 1 行" in row["detail"]


def test_export_requires_organizer_or_admin(
    client: FlaskClient,
    conn: sqlite3.Connection,
) -> None:
    """普通用户不能导出名单,管理员可以导出任意活动。"""
    ids = _prepare_confirmed(client, conn)
    anonymous = client.get(f"/api/events/{ids['event_id']}/export.csv")
    assert anonymous.status_code == 401
    login(client, "alice")
    forbidden = client.get(f"/api/events/{ids['event_id']}/export.csv")
    assert forbidden.status_code == 403
    client.post("/api/auth/logout", headers=XHR)
    login(client, "admin1")
    assert client.get(f"/api/events/{ids['event_id']}/export.csv").status_code == 200


def test_logs_require_admin(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """操作日志仅管理员可见。"""
    make_user(conn, "alice")
    assert client.get("/api/logs").status_code == 401
    login(client, "alice")
    response = client.get("/api/logs")
    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "FORBIDDEN"


def test_logs_filter_by_action(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """按 action 过滤只返回匹配的记录。"""
    make_user(conn, "admin1", "ADMIN")
    login(client, "admin1")
    data = client.get("/api/logs?action=LOGIN_SUCCESS").get_json()["data"]
    assert data["total"] >= 1
    assert data["items"]
    assert {item["action"] for item in data["items"]} == {"LOGIN_SUCCESS"}
    assert data["items"][0]["actor_name"]
    assert data["items"][0]["created_at"]


def test_logs_pagination_and_date_range(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """分页字段齐全,日期区间过滤可用。"""
    make_user(conn, "admin1", "ADMIN")
    login(client, "admin1")
    data = client.get(
        "/api/logs?page=1&page_size=2&date_from=2000-01-01&date_to=2099-12-31"
    ).get_json()["data"]
    assert data["page"] == 1
    assert data["page_size"] == 2
    assert data["pages"] >= 1
    assert len(data["items"]) <= 2


def test_logs_invalid_actor_id(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """actor_id 非整数返回 400。"""
    make_user(conn, "admin1", "ADMIN")
    login(client, "admin1")
    response = client.get("/api/logs?actor_id=abc")
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "VALIDATION_ERROR"


def test_health_is_public(client: FlaskClient) -> None:
    """健康检查无需登录,返回 ok 与当前时间。"""
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["status"] == "ok"
    assert data["now"].endswith("Z")
    assert isinstance(data["events"], int)
