"""报名、票券与候补接口测试:下单、确认、取消、二维码与并发占位。"""

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from flask import Flask
from flask.testing import FlaskClient
from service_helpers import T0, iso
from test_api_auth import XHR, login, make_user, setup_event


def _register(client: FlaskClient, ids: dict[str, int], key: str = "k1"):
    """提交占位报名。"""
    return client.post(
        "/api/registrations",
        json={
            "session_id": ids["session_id"],
            "ticket_type_id": ids["ticket_type_id"],
            "idempotency_key": key,
        },
        headers=XHR,
    )


def _confirm(client: FlaskClient, registration_id: int):
    """确认报名并出票。"""
    return client.post(f"/api/registrations/{registration_id}/confirm", headers=XHR)


def _confirm_new(client: FlaskClient, ids: dict[str, int], key: str = "k1") -> dict:
    """报名并立即确认,返回 registration 载荷。"""
    created = _register(client, ids, key).get_json()["data"]["registration"]
    response = _confirm(client, int(created["id"]))
    assert response.status_code == 200, response.get_json()
    return response.get_json()["data"]["registration"]


def test_register_confirm_issues_ticket(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """报名返回 201 PENDING 与过期时间,确认后出票。"""
    ids = setup_event(conn, quota=1)
    make_user(conn, "alice")
    login(client, "alice")
    created = _register(client, ids)
    assert created.status_code == 201
    registration = created.get_json()["data"]["registration"]
    assert registration["status"] == "PENDING"
    assert registration["expires_at"]
    confirmed = _confirm(client, int(registration["id"]))
    assert confirmed.status_code == 200
    data = confirmed.get_json()["data"]
    assert data["registration"]["status"] == "CONFIRMED"
    assert data["ticket"]["ticket_no"].startswith("EVT-")
    assert data["already_confirmed"] is False
    again = _confirm(client, int(registration["id"]))
    assert again.get_json()["data"]["already_confirmed"] is True


def test_register_requires_login(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """未登录报名返回 401。"""
    ids = setup_event(conn, quota=1)
    response = _register(client, ids)
    assert response.status_code == 401
    assert response.get_json()["error"]["code"] == "UNAUTHORIZED"


def test_register_is_idempotent(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """同一幂等键重复提交返回 200 与同一条报名。"""
    ids = setup_event(conn, quota=2)
    make_user(conn, "alice")
    login(client, "alice")
    first = _register(client, ids, "same-key")
    second = _register(client, ids, "same-key")
    assert first.status_code == 201
    assert second.status_code == 200
    assert first.get_json()["data"]["registration"]["id"] == second.get_json()["data"][
        "registration"
    ]["id"]
    items = client.get("/api/registrations/mine").get_json()["data"]["items"]
    assert len(items) == 1


def test_duplicate_registration_conflicts(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """同一场次重复报名(不同幂等键)返回 409。"""
    ids = setup_event(conn, quota=2)
    make_user(conn, "alice")
    login(client, "alice")
    assert _register(client, ids, "a").status_code == 201
    duplicated = _register(client, ids, "b")
    assert duplicated.status_code == 409
    assert duplicated.get_json()["error"]["code"] == "DUPLICATE_REGISTRATION"


def test_sold_out_when_quota_used(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """名额被占满后其他人报名返回 409 SOLD_OUT。"""
    ids = setup_event(conn, quota=1)
    make_user(conn, "alice")
    make_user(conn, "bob")
    login(client, "alice")
    assert _register(client, ids, "alice").status_code == 201
    client.post("/api/auth/logout", headers=XHR)
    login(client, "bob")
    sold_out = _register(client, ids, "bob")
    assert sold_out.status_code == 409
    assert sold_out.get_json()["error"]["code"] == "SOLD_OUT"


def test_register_after_deadline_is_409(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """报名截止后提交返回 409 DEADLINE_PASSED。"""
    ids = setup_event(conn, quota=2)
    conn.execute(
        "UPDATE sessions SET signup_deadline = ? WHERE id = ?",
        (iso(T0 - timedelta(minutes=5)), ids["session_id"]),
    )
    make_user(conn, "alice")
    login(client, "alice")
    response = _register(client, ids)
    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "DEADLINE_PASSED"


def test_cancel_releases_quota_and_promotes_waitlist(
    client: FlaskClient,
    conn: sqlite3.Connection,
) -> None:
    """取消报名释放名额并把队首候补转成 PENDING 报名。"""
    ids = setup_event(conn, quota=1)
    make_user(conn, "alice")
    make_user(conn, "bob")
    login(client, "alice")
    registration = _confirm_new(client, ids, "alice")
    client.post("/api/auth/logout", headers=XHR)
    login(client, "bob")
    joined = client.post(
        "/api/waitlist",
        json={"session_id": ids["session_id"], "ticket_type_id": ids["ticket_type_id"]},
        headers=XHR,
    )
    assert joined.status_code == 201
    client.post("/api/auth/logout", headers=XHR)
    login(client, "alice")
    cancelled = client.post(
        f"/api/registrations/{registration['id']}/cancel",
        json={"reason": "临时有事"},
        headers=XHR,
    )
    assert cancelled.status_code == 200
    data = cancelled.get_json()["data"]
    assert data["registration"]["status"] == "CANCELLED"
    assert data["registration"]["cancel_reason"] == "临时有事"
    assert data["promoted_registration"] is not None
    client.post("/api/auth/logout", headers=XHR)
    login(client, "bob")
    waitlist = client.get("/api/waitlist/mine").get_json()["data"]["items"]
    assert waitlist[0]["status"] == "PROMOTED"
    mine = client.get("/api/registrations/mine").get_json()["data"]["items"]
    assert mine[0]["status"] == "PENDING"


def test_waitlist_rejected_when_tickets_available(
    client: FlaskClient,
    conn: sqlite3.Connection,
) -> None:
    """仍有余票时加入候补返回 409 TICKETS_AVAILABLE。"""
    ids = setup_event(conn, quota=3)
    make_user(conn, "bob")
    login(client, "bob")
    response = client.post(
        "/api/waitlist",
        json={"session_id": ids["session_id"], "ticket_type_id": ids["ticket_type_id"]},
        headers=XHR,
    )
    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "TICKETS_AVAILABLE"


def test_waitlist_join_leave_and_list(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """候补加入返回 201,列表补齐名称字段,退出返回 ok。"""
    ids = setup_event(conn, quota=1)
    make_user(conn, "alice")
    make_user(conn, "bob")
    login(client, "alice")
    assert _register(client, ids, "alice").status_code == 201
    client.post("/api/auth/logout", headers=XHR)
    login(client, "bob")
    joined = client.post(
        "/api/waitlist",
        json={"session_id": ids["session_id"], "ticket_type_id": ids["ticket_type_id"]},
        headers=XHR,
    )
    assert joined.status_code == 201
    waitlist_id = int(joined.get_json()["data"]["waitlist"]["id"])
    items = client.get("/api/waitlist/mine").get_json()["data"]["items"]
    assert items[0]["event_title"] == "拾光音乐会"
    assert items[0]["session_name"] == "晚场"
    assert items[0]["ticket_type_name"] == "普通票"
    left = client.delete(f"/api/waitlist/{waitlist_id}", headers=XHR)
    assert left.status_code == 200
    assert left.get_json()["data"] == {"ok": True}
    after = client.get("/api/waitlist/mine").get_json()["data"]["items"]
    assert [item["status"] for item in after] == ["CANCELLED"]


def test_waitlist_join_twice_returns_existing(
    client: FlaskClient,
    conn: sqlite3.Connection,
) -> None:
    """重复加入同一候补返回 200 与原记录,不新增行。"""
    ids = setup_event(conn, quota=1)
    make_user(conn, "alice")
    make_user(conn, "bob")
    login(client, "alice")
    assert _register(client, ids, "alice").status_code == 201
    client.post("/api/auth/logout", headers=XHR)
    login(client, "bob")
    payload = {"session_id": ids["session_id"], "ticket_type_id": ids["ticket_type_id"]}
    first = client.post("/api/waitlist", json=payload, headers=XHR)
    second = client.post("/api/waitlist", json=payload, headers=XHR)
    assert first.status_code == 201
    assert second.status_code == 200
    first_id = first.get_json()["data"]["waitlist"]["id"]
    assert second.get_json()["data"]["waitlist"]["id"] == first_id


def test_my_registrations_expose_nested_payload(
    client: FlaskClient,
    conn: sqlite3.Connection,
) -> None:
    """我的报名每项带 event/session/ticket_type/ticket 嵌套。"""
    ids = setup_event(conn, quota=1)
    make_user(conn, "alice")
    login(client, "alice")
    _confirm_new(client, ids, "alice")
    item = client.get("/api/registrations/mine").get_json()["data"]["items"][0]
    assert item["event"]["title"] == "拾光音乐会"
    assert item["event"]["city"] == "上海"
    assert item["session"]["name"] == "晚场"
    assert item["session"]["start_time"]
    assert item["ticket_type"]["name"] == "普通票"
    assert item["ticket_type"]["price_cents"] == 8800
    assert item["ticket"]["ticket_no"].startswith("EVT-")


def test_my_tickets_expose_card_fields(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """我的票券包含票卡展示所需的扁平字段。"""
    ids = setup_event(conn, quota=1)
    make_user(conn, "alice")
    login(client, "alice")
    _confirm_new(client, ids, "alice")
    ticket = client.get("/api/tickets/mine").get_json()["data"]["items"][0]
    assert ticket["event_title"] == "拾光音乐会"
    assert ticket["event_venue"] == "拾光剧场"
    assert ticket["session_name"] == "晚场"
    assert ticket["ticket_type_name"] == "普通票"
    assert ticket["price_cents"] == 8800
    assert ticket["registration_status"] == "CONFIRMED"
    assert ticket["qr_token"]


def test_qrcode_returns_png(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """二维码接口返回 PNG 二进制。"""
    ids = setup_event(conn, quota=1)
    make_user(conn, "alice")
    login(client, "alice")
    _confirm_new(client, ids, "alice")
    ticket = client.get("/api/tickets/mine").get_json()["data"]["items"][0]
    response = client.get(f"/api/tickets/{ticket['id']}/qrcode")
    assert response.status_code == 200
    assert response.mimetype == "image/png"
    assert response.data.startswith(b"\x89PNG")


def test_qrcode_permissions(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """票券二维码仅本人、ADMIN 或 INSPECTOR 可读。"""
    ids = setup_event(conn, quota=1)
    make_user(conn, "alice")
    make_user(conn, "bob")
    make_user(conn, "admin1", "ADMIN")
    login(client, "alice")
    _confirm_new(client, ids, "alice")
    ticket_id = client.get("/api/tickets/mine").get_json()["data"]["items"][0]["id"]
    client.post("/api/auth/logout", headers=XHR)
    login(client, "bob")
    forbidden = client.get(f"/api/tickets/{ticket_id}/qrcode")
    assert forbidden.status_code == 403
    client.post("/api/auth/logout", headers=XHR)
    login(client, "admin1")
    assert client.get(f"/api/tickets/{ticket_id}/qrcode").status_code == 200


def test_confirm_other_users_registration_is_403(
    client: FlaskClient,
    conn: sqlite3.Connection,
) -> None:
    """确认他人的报名返回 403。"""
    ids = setup_event(conn, quota=1)
    make_user(conn, "alice")
    make_user(conn, "bob")
    login(client, "alice")
    created = _register(client, ids, "alice").get_json()["data"]["registration"]
    client.post("/api/auth/logout", headers=XHR)
    login(client, "bob")
    response = _confirm(client, int(created["id"]))
    assert response.status_code == 403


def test_concurrent_registration_only_one_succeeds(app: Flask, conn: sqlite3.Connection) -> None:
    """两个用户并发抢最后一个名额,只有一个 201,另一个 409。"""
    ids = setup_event(conn, quota=1)
    make_user(conn, "alice")
    make_user(conn, "bob")

    def attempt(username: str) -> int:
        with app.test_client() as thread_client:
            login(thread_client, username)
            return _register(thread_client, ids, username).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(attempt, ["alice", "bob"]))
    assert sorted(codes) == [201, 409]


@pytest.mark.parametrize("endpoint", ["/api/registrations", "/api/waitlist"])
@pytest.mark.parametrize("field", ["session_id", "ticket_type_id"])
@pytest.mark.parametrize("bad", [True, 1.9, "1.5", "abc", float("inf"), float("nan"), []])
def test_ticket_endpoints_reject_non_integer_ids(
    client: FlaskClient,
    conn: sqlite3.Connection,
    endpoint: str,
    field: str,
    bad: object,
) -> None:
    """票务主键不能由布尔、小数、非数字文本、非有限数或容器隐式转换。"""
    ids = setup_event(conn, quota=2)
    make_user(conn, "alice")
    login(client, "alice")
    payload = {
        "session_id": ids["session_id"],
        "ticket_type_id": ids["ticket_type_id"],
        "idempotency_key": "bad-id",
    }
    payload[field] = bad
    response = client.post(endpoint, json=payload, headers=XHR)
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "VALIDATION_ERROR"
    assert conn.execute("SELECT COUNT(*) FROM registrations").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM waitlist").fetchone()[0] == 0


def test_registration_rejects_non_finite_raw_json(
    client: FlaskClient,
    conn: sqlite3.Connection,
) -> None:
    """JSON 数字超出双精度范围时也不能触发 500。"""
    ids = setup_event(conn, quota=2)
    make_user(conn, "alice")
    login(client, "alice")
    raw = (
        '{"session_id":1e400,"ticket_type_id":'
        f'{ids["ticket_type_id"]},"idempotency_key":"huge"}}'
    )
    response = client.post(
        "/api/registrations",
        data=raw,
        content_type="application/json",
        headers=XHR,
    )
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("reason", [{}, [], 123, True, "超" * 501])
def test_cancel_rejects_non_text_or_oversized_reason(
    client: FlaskClient,
    conn: sqlite3.Connection,
    reason: object,
) -> None:
    """取消原因可为空,但非文本与超长内容必须返回 400 且不改变占位。"""
    ids = setup_event(conn, quota=1)
    make_user(conn, "alice")
    login(client, "alice")
    registration = _register(client, ids).get_json()["data"]["registration"]
    reg_id = int(registration["id"])
    response = client.post(
        f"/api/registrations/{reg_id}/cancel",
        json={"reason": reason},
        headers=XHR,
    )
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "VALIDATION_ERROR"
    row = conn.execute("SELECT status FROM registrations WHERE id = ?", (reg_id,)).fetchone()
    assert row["status"] == "PENDING"
    ticket_type = conn.execute(
        "SELECT reserved FROM ticket_types WHERE id = ?", (ids["ticket_type_id"],)
    ).fetchone()
    assert ticket_type["reserved"] == 1


def test_cancel_trims_reason_and_allows_blank(
    client: FlaskClient,
    conn: sqlite3.Connection,
) -> None:
    """合法文本去除首尾空白;纯空白按未填写原因处理。"""
    ids = setup_event(conn, quota=2)
    make_user(conn, "alice")
    login(client, "alice")
    first = _register(client, ids, "trim").get_json()["data"]["registration"]
    trimmed = client.post(
        f"/api/registrations/{first['id']}/cancel",
        json={"reason": "  行程变更  "},
        headers=XHR,
    )
    assert trimmed.status_code == 200
    assert trimmed.get_json()["data"]["registration"]["cancel_reason"] == "行程变更"
    second = _register(client, ids, "blank").get_json()["data"]["registration"]
    blank = client.post(
        f"/api/registrations/{second['id']}/cancel",
        json={"reason": "   "},
        headers=XHR,
    )
    assert blank.status_code == 200
    assert blank.get_json()["data"]["registration"]["cancel_reason"] is None
