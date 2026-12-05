"""页面路由测试:公开页、登录跳转、角色 403 与错误页渲染。"""

from __future__ import annotations

import sqlite3

import pytest
from flask.testing import FlaskClient
from service_helpers import event_payload
from test_api_auth import XHR, actor, login, make_user, setup_event

from app.models import CurrentUser
from app.services.auth_service import reset_login_attempts
from app.services.event_service import EventService


@pytest.fixture(autouse=True)
def _reset_login_attempts() -> None:
    """清除跨测试残留的登录失败计数(认证服务用模块级全局状态)。"""
    reset_login_attempts()


def _is_html(response) -> bool:
    """判断响应是否为 HTML 页面。"""
    return response.mimetype == "text/html"


def _draft_event(conn: sqlite3.Connection, organizer: CurrentUser) -> int:
    """通过服务层造一个草稿活动。"""
    detail = EventService(conn).create(organizer, event_payload(title="内部草稿"))
    return detail.summary.id


def test_home_renders_event_list(client: FlaskClient) -> None:
    """首页渲染活动列表并注入当前用户上下文。"""
    response = client.get("/")
    assert response.status_code == 200
    assert _is_html(response)
    body = response.get_data(as_text=True)
    assert 'id="eventGrid"' in body
    assert "__USER__" in body


def test_events_list_page(client: FlaskClient) -> None:
    """活动列表页可独立访问。"""
    response = client.get("/events")
    assert response.status_code == 200
    assert 'id="filterForm"' in response.get_data(as_text=True)


def test_event_detail_page_is_public(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """已发布活动的详情页对访客开放。"""
    ids = setup_event(conn, quota=1)
    response = client.get(f"/events/{ids['event_id']}")
    assert response.status_code == 200
    assert _is_html(response)
    assert 'id="pageRoot"' in response.get_data(as_text=True)


def test_draft_detail_page_returns_404(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """未发布活动的详情页对访客渲染 404 错误页。"""
    organizer = actor(make_user(conn, "org1", "ORGANIZER"), "ORGANIZER")
    event_id = _draft_event(conn, organizer)
    response = client.get(f"/events/{event_id}")
    assert response.status_code == 404
    assert _is_html(response)
    assert "error-page" in response.get_data(as_text=True)


def test_login_page_renders(client: FlaskClient) -> None:
    """登录页可访问且含登录/注册切换。"""
    response = client.get("/login")
    assert response.status_code == 200
    assert 'id="tabLogin"' in response.get_data(as_text=True)


def test_my_pages_redirect_anonymous(client: FlaskClient) -> None:
    """未登录访问我的页面 302 到登录页并带 next。"""
    for path in ("/me/registrations", "/me/tickets"):
        response = client.get(path)
        assert response.status_code == 302
        assert response.headers["Location"].startswith("/login?next=")


def test_my_pages_render_when_logged_in(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """登录后我的报名与我的票券页面正常渲染。"""
    make_user(conn, "alice")
    login(client, "alice")
    registrations = client.get("/me/registrations")
    assert registrations.status_code == 200
    assert 'id="statPending"' in registrations.get_data(as_text=True)
    tickets = client.get("/me/tickets")
    assert tickets.status_code == 200
    assert 'id="ticketCount"' in tickets.get_data(as_text=True)


def test_organizer_pages_for_organizer(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """主办方可以进入活动管理与新建页面。"""
    ids = setup_event(conn, quota=1)
    login(client, "org1")
    events = client.get("/organizer/events")
    assert events.status_code == 200
    assert 'id="newEventBtn"' in events.get_data(as_text=True)
    new_page = client.get("/organizer/events/new")
    assert new_page.status_code == 200
    assert 'id="pageTitle"' in new_page.get_data(as_text=True)
    edit_page = client.get(f"/organizer/events/{ids['event_id']}/edit")
    assert edit_page.status_code == 200


def test_organizer_pages_forbidden_for_participant(
    client: FlaskClient,
    conn: sqlite3.Connection,
) -> None:
    """普通用户访问主办方页面得到 403 错误页。"""
    make_user(conn, "alice")
    login(client, "alice")
    response = client.get("/organizer/events")
    assert response.status_code == 403
    assert _is_html(response)
    assert "没有访问权限" in response.get_data(as_text=True)


def test_organizer_cannot_edit_others_event(
    client: FlaskClient,
    conn: sqlite3.Connection,
) -> None:
    """非属主主办方编辑他人活动返回 403。"""
    ids = setup_event(conn, quota=1)
    make_user(conn, "org2", "ORGANIZER")
    login(client, "org2")
    response = client.get(f"/organizer/events/{ids['event_id']}/edit")
    assert response.status_code == 403
    assert "没有访问权限" in response.get_data(as_text=True)


def test_organizer_stats_page(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """属主可以打开统计页,管理员也可以。"""
    ids = setup_event(conn, quota=1)
    login(client, "org1")
    response = client.get(f"/organizer/events/{ids['event_id']}/stats")
    assert response.status_code == 200
    assert 'id="statsTitle"' in response.get_data(as_text=True)


def test_admin_pages_require_admin(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """审核页与日志页仅管理员可访问。"""
    make_user(conn, "alice")
    make_user(conn, "admin1", "ADMIN")
    login(client, "alice")
    assert client.get("/admin/reviews").status_code == 403
    assert client.get("/admin/logs").status_code == 403
    client.post("/api/auth/logout", headers=XHR)
    login(client, "admin1")
    reviews = client.get("/admin/reviews")
    assert reviews.status_code == 200
    assert 'id="reviewState"' in reviews.get_data(as_text=True)
    logs = client.get("/admin/logs")
    assert logs.status_code == 200
    assert 'id="logForm"' in logs.get_data(as_text=True)


def test_checkin_page_requires_inspector(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """检票页需要 INSPECTOR 或 ADMIN。"""
    make_user(conn, "alice")
    make_user(conn, "staff01", "INSPECTOR")
    login(client, "alice")
    assert client.get("/checkin").status_code == 403
    client.post("/api/auth/logout", headers=XHR)
    login(client, "staff01")
    response = client.get("/checkin")
    assert response.status_code == 200
    assert 'id="ticketInput"' in response.get_data(as_text=True)


def test_unknown_page_renders_404_html(client: FlaskClient) -> None:
    """未知页面返回 404 HTML 错误页,不是 JSON。"""
    response = client.get("/nope")
    assert response.status_code == 404
    assert _is_html(response)
    assert "页面走丢了" in response.get_data(as_text=True)
