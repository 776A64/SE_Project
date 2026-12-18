"""活动接口测试:检索、详情、余票、草稿流转与审核。"""

from __future__ import annotations

import sqlite3
from typing import Any

from flask.testing import FlaskClient
from service_helpers import event_payload
from test_api_auth import XHR, actor, login, make_user, setup_event

from app.models import CurrentUser
from app.services.event_service import EventService


def _payload(
    title: str = "拾光音乐会",
    city: str = "上海",
    price: int = 8800,
    quota: int = 5,
) -> dict[str, Any]:
    """构造自定义价格与城市的活动载荷。"""
    payload = event_payload(quota=quota, title=title)
    payload["city"] = city
    payload["sessions"][0]["ticket_types"][0]["price_cents"] = price
    return payload


def _org(conn: sqlite3.Connection, name: str = "org1") -> CurrentUser:
    """创建主办方用户并返回服务层 actor。"""
    return actor(make_user(conn, name, "ORGANIZER"), "ORGANIZER")


def _admin(conn: sqlite3.Connection, name: str = "admin1") -> CurrentUser:
    """创建管理员用户并返回服务层 actor。"""
    return actor(make_user(conn, name, "ADMIN"), "ADMIN")


def _publish(conn: sqlite3.Connection, payload: dict[str, Any]) -> int:
    """通过服务层创建并审核发布活动,返回活动 id。"""
    organizer = _org(conn)
    service = EventService(conn)
    detail = service.create(organizer, payload)
    event_id = detail.summary.id
    service.submit(organizer, event_id)
    service.approve(_admin(conn), event_id)
    return event_id


def _create_draft(conn: sqlite3.Connection, payload: dict[str, Any]) -> int:
    """通过服务层创建草稿活动,返回活动 id。"""
    detail = EventService(conn).create(_org(conn), payload)
    return detail.summary.id


def test_list_only_shows_published_events(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """公开列表只包含已发布活动,草稿不出现。"""
    published_id = _publish(conn, _payload(title="已发布活动"))
    _create_draft(conn, _payload(title="草稿活动"))
    response = client.get("/api/events")
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["total"] == 1
    assert data["items"][0]["id"] == published_id
    assert data["items"][0]["title"] == "已发布活动"


def test_list_filters_by_keyword_and_city(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """keyword 与 city 过滤生效。"""
    _publish(conn, _payload(title="城市之光", city="上海"))
    _publish(conn, _payload(title="山海之间", city="北京"))
    by_keyword = client.get("/api/events?keyword=城市").get_json()["data"]
    assert by_keyword["total"] == 1
    assert by_keyword["items"][0]["title"] == "城市之光"
    by_city = client.get("/api/events?city=北京").get_json()["data"]
    assert by_city["total"] == 1
    assert by_city["items"][0]["city"] == "北京"


def test_list_sorts_by_price(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """sort=price_asc 时按最低价升序。"""
    _publish(conn, _payload(title="贵票", price=20000))
    _publish(conn, _payload(title="便宜票", price=1000))
    data = client.get("/api/events?sort=price_asc").get_json()["data"]
    titles = [item["title"] for item in data["items"]]
    assert titles == ["便宜票", "贵票"]


def test_list_invalid_sort_is_400(client: FlaskClient) -> None:
    """非法排序值返回 400。"""
    response = client.get("/api/events?sort=bogus")
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "VALIDATION_ERROR"


def test_list_paginates(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """分页返回 page/page_size/pages 与对应条数。"""
    for index in range(3):
        _publish(conn, _payload(title=f"活动{index}"))
    data = client.get("/api/events?page=2&page_size=2").get_json()["data"]
    assert data["total"] == 3
    assert data["page"] == 2
    assert data["page_size"] == 2
    assert data["pages"] == 2
    assert len(data["items"]) == 1


def test_detail_of_draft_is_404_for_guest(
    client: FlaskClient,
    conn: sqlite3.Connection,
) -> None:
    """未发布活动的详情对访客返回 404。"""
    draft_id = _create_draft(conn, _payload(title="内部草稿"))
    response = client.get(f"/api/events/{draft_id}")
    assert response.status_code == 404
    assert response.get_json()["error"]["code"] == "NOT_FOUND"


def test_detail_is_visible_to_owner(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """主办方可以查看自己的草稿详情。"""
    make_user(conn, "org1", "ORGANIZER")
    detail = EventService(conn).create(_org(conn), _payload(title="我的草稿"))
    login(client, "org1")
    response = client.get(f"/api/events/{detail.summary.id}")
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["status"] == "DRAFT"
    assert data["sessions"][0]["ticket_types"][0]["quota"] == 5
    assert data["organizer_name"]


def test_availability_by_session(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """余票接口按场次返回票种与剩余量。"""
    ids = setup_event(conn, quota=2)
    whole = client.get(f"/api/events/{ids['event_id']}/availability").get_json()["data"]
    assert whole["sessions"][0]["ticket_types"][0]["available"] == 2
    one = client.get(
        f"/api/events/{ids['event_id']}/availability?session_id={ids['session_id']}"
    ).get_json()["data"]
    assert one["session_id"] == ids["session_id"]
    assert one["ticket_types"][0]["id"] == ids["ticket_type_id"]


def test_availability_of_unpublished_event_is_private(
    client: FlaskClient,
    conn: sqlite3.Connection,
) -> None:
    """草稿余票与详情同等保护:访客和其他用户 404,属主与管理员可见。"""
    make_user(conn, "org1", "ORGANIZER")
    make_user(conn, "alice")
    make_user(conn, "admin1", "ADMIN")
    draft_id = _create_draft(conn, _payload(title="未公开草稿"))
    url = f"/api/events/{draft_id}/availability"
    assert client.get(url).status_code == 404
    login(client, "alice")
    assert client.get(url).status_code == 404
    client.post("/api/auth/logout", headers=XHR)
    login(client, "org1")
    owner = client.get(url)
    assert owner.status_code == 200
    assert owner.get_json()["data"]["event_id"] == draft_id
    client.post("/api/auth/logout", headers=XHR)
    login(client, "admin1")
    assert client.get(url).status_code == 200


def test_create_event_requires_login_and_role(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """未登录返回 401,非主办方返回 403。"""
    anonymous = client.post("/api/events", json=_payload(), headers=XHR)
    assert anonymous.status_code == 401
    make_user(conn, "alice")
    login(client, "alice")
    forbidden = client.post("/api/events", json=_payload(), headers=XHR)
    assert forbidden.status_code == 403
    assert forbidden.get_json()["error"]["code"] == "FORBIDDEN"


def test_create_event_returns_201_draft(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """主办方创建活动返回 201 与草稿详情。"""
    make_user(conn, "org1", "ORGANIZER")
    login(client, "org1")
    response = client.post("/api/events", json=_payload(title="新活动"), headers=XHR)
    assert response.status_code == 201
    data = response.get_json()["data"]
    assert data["title"] == "新活动"
    assert data["status"] == "DRAFT"
    assert len(data["sessions"]) == 1


def test_update_rejects_stale_version(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """expected_version 过期返回 409 VERSION_CONFLICT,匹配时更新成功。"""
    make_user(conn, "org1", "ORGANIZER")
    detail = EventService(conn).create(_org(conn), _payload(title="旧标题"))
    event_id = detail.summary.id
    login(client, "org1")
    version = client.get(f"/api/events/{event_id}").get_json()["data"]["version"]
    stale = _payload(title="新标题")
    stale["expected_version"] = version + 5
    conflict = client.put(f"/api/events/{event_id}", json=stale, headers=XHR)
    assert conflict.status_code == 409
    assert conflict.get_json()["error"]["code"] == "VERSION_CONFLICT"
    fresh = _payload(title="新标题")
    fresh["expected_version"] = version
    updated = client.put(f"/api/events/{event_id}", json=fresh, headers=XHR)
    assert updated.status_code == 200
    assert updated.get_json()["data"]["title"] == "新标题"


def test_submit_and_withdraw(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """提交审核进入待审核,撤回回到草稿。"""
    make_user(conn, "org1", "ORGANIZER")
    event_id = _create_draft(conn, _payload())
    login(client, "org1")
    submitted = client.post(f"/api/events/{event_id}/submit", headers=XHR)
    assert submitted.status_code == 200
    assert submitted.get_json()["data"]["status"] == "PENDING_REVIEW"
    withdrawn = client.post(f"/api/events/{event_id}/withdraw", headers=XHR)
    assert withdrawn.get_json()["data"]["status"] == "DRAFT"


def test_approve_requires_admin(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """审核通过只有 ADMIN 可以调用。"""
    event_id = _create_draft(conn, _payload())
    make_user(conn, "org1", "ORGANIZER")
    make_user(conn, "admin1", "ADMIN")
    EventService(conn).submit(_org(conn), event_id)
    login(client, "org1")
    forbidden = client.post(f"/api/admin/events/{event_id}/approve", headers=XHR)
    assert forbidden.status_code == 403
    client.post("/api/auth/logout", headers=XHR)
    login(client, "admin1")
    approved = client.post(f"/api/admin/events/{event_id}/approve", headers=XHR)
    assert approved.status_code == 200
    assert approved.get_json()["data"]["status"] == "PUBLISHED"


def test_reject_requires_reason(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """驳回必须带理由,成功后状态为 REJECTED 且带 reject_reason。"""
    event_id = _create_draft(conn, _payload())
    make_user(conn, "admin1", "ADMIN")
    EventService(conn).submit(_org(conn), event_id)
    login(client, "admin1")
    empty = client.post(f"/api/admin/events/{event_id}/reject", json={}, headers=XHR)
    assert empty.status_code == 400
    rejected = client.post(
        f"/api/admin/events/{event_id}/reject",
        json={"reason": "资料不完整"},
        headers=XHR,
    )
    assert rejected.status_code == 200
    data = rejected.get_json()["data"]
    assert data["status"] == "REJECTED"
    assert data["reject_reason"] == "资料不完整"


def test_cancel_event(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """已发布活动可以取消,状态变为 CANCELLED。"""
    make_user(conn, "org1", "ORGANIZER")
    event_id = _publish(conn, _payload())
    login(client, "org1")
    response = client.post(
        f"/api/events/{event_id}/cancel",
        json={"reason": "场地故障"},
        headers=XHR,
    )
    assert response.status_code == 200
    assert response.get_json()["data"]["status"] == "CANCELLED"


def test_organizer_events_lists_all_statuses(
    client: FlaskClient,
    conn: sqlite3.Connection,
) -> None:
    """主办方列表包含草稿,非主办方返回 403。"""
    make_user(conn, "org1", "ORGANIZER")
    make_user(conn, "alice")
    _create_draft(conn, _payload(title="草稿一"))
    _publish(conn, _payload(title="已发布一"))
    login(client, "org1")
    data = client.get("/api/organizer/events").get_json()["data"]
    assert data["total"] == 2
    assert {item["status"] for item in data["items"]} == {"DRAFT", "PUBLISHED"}
    assert data["items"][0]["min_price_cents"] is not None
    client.post("/api/auth/logout", headers=XHR)
    login(client, "alice")
    assert client.get("/api/organizer/events").status_code == 403


def test_admin_events_filters_status(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """待审列表可按状态过滤,非法状态 400,非管理员 403。"""
    event_id = _create_draft(conn, _payload(title="待审活动"))
    make_user(conn, "admin1", "ADMIN")
    make_user(conn, "alice")
    EventService(conn).submit(_org(conn), event_id)
    login(client, "admin1")
    data = client.get("/api/admin/events?status=PENDING_REVIEW").get_json()["data"]
    assert data["total"] == 1
    assert data["items"][0]["id"] == event_id
    assert client.get("/api/admin/events?status=NOPE").status_code == 400
    client.post("/api/auth/logout", headers=XHR)
    login(client, "alice")
    assert client.get("/api/admin/events").status_code == 403
