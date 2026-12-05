"""认证接口测试,并为其它 API 测试提供登录与造数工具。"""

from __future__ import annotations

import sqlite3

import pytest
from flask.testing import FlaskClient
from service_helpers import publish_event

from app.models import CurrentUser
from app.repositories import users as user_repo
from app.security import hash_password
from app.services.auth_service import reset_login_attempts

PASSWORD = "Passw0rd123"
XHR = {"X-Requested-With": "XMLHttpRequest"}


def make_user(
    conn: sqlite3.Connection,
    username: str,
    *roles: str,
    password: str = PASSWORD,
) -> int:
    """直接经仓储创建可登录用户并授予角色,返回 user_id(同名用户复用)。"""
    existing = user_repo.get_by_username(conn, username)
    if existing is not None:
        user_id = int(existing["id"])
        granted = tuple(roles) or ("PARTICIPANT",)
        for role in granted:
            user_repo.add_role(conn, user_id, role)
        return user_id
    row = user_repo.create(conn, username, hash_password(password), username)
    user_id = int(row["id"])
    for role in roles or ("PARTICIPANT",):
        user_repo.add_role(conn, user_id, role)
    return user_id


def actor(user_id: int, *roles: str) -> CurrentUser:
    """构造服务层 actor,供测试直接造数据。"""
    return CurrentUser(id=user_id, display_name=f"u{user_id}", roles=list(roles) or ["PARTICIPANT"])


def login(client: FlaskClient, username: str, password: str = PASSWORD) -> dict:
    """登录并返回响应里的 user 载荷。"""
    response = client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
        headers=XHR,
    )
    assert response.status_code == 200, response.get_json()
    return response.get_json()["data"]["user"]


def login_as(client: FlaskClient, conn: sqlite3.Connection, username: str) -> dict:
    """创建(或复用)用户并登录,返回 user 载荷。"""
    if user_repo.get_by_username(conn, username) is None:
        make_user(conn, username)
    return login(client, username)


def setup_event(conn: sqlite3.Connection, quota: int = 1) -> dict[str, int]:
    """造一个已发布活动,返回主办方/管理员/活动/场次/票种 id。"""
    organizer_id = make_user(conn, "org1", "ORGANIZER")
    admin_id = make_user(conn, "admin1", "ADMIN")
    event_id, session_id, ticket_type_id = publish_event(
        conn,
        actor(organizer_id, "ORGANIZER"),
        actor(admin_id, "ADMIN"),
        quota,
    )
    return {
        "organizer_id": organizer_id,
        "admin_id": admin_id,
        "event_id": event_id,
        "session_id": session_id,
        "ticket_type_id": ticket_type_id,
    }


def test_login_success_returns_user_and_roles(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """登录成功返回 user(含 roles),并写入会话。"""
    make_user(conn, "alice")
    response = client.post(
        "/api/auth/login",
        json={"username": "alice", "password": PASSWORD},
        headers=XHR,
    )
    assert response.status_code == 200
    payload = response.get_json()["data"]["user"]
    assert payload["username"] == "alice"
    assert payload["roles"] == ["PARTICIPANT"]
    assert "password_hash" not in payload
    assert client.get("/api/auth/me").status_code == 200


def test_login_wrong_password_is_401(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """密码错误返回 401 INVALID_CREDENTIALS。"""
    make_user(conn, "alice")
    response = client.post(
        "/api/auth/login",
        json={"username": "alice", "password": "WrongPass123"},
        headers=XHR,
    )
    assert response.status_code == 401
    assert response.get_json()["error"]["code"] == "INVALID_CREDENTIALS"


def test_login_unknown_user_is_401(client: FlaskClient) -> None:
    """用户不存在同样是 401,不泄露账号是否存在。"""
    response = client.post(
        "/api/auth/login",
        json={"username": "nobody", "password": PASSWORD},
        headers=XHR,
    )
    assert response.status_code == 401
    assert response.get_json()["error"]["message"] == "用户名或密码错误"


def test_login_missing_password_is_400(client: FlaskClient) -> None:
    """缺少密码返回 400 VALIDATION_ERROR。"""
    response = client.post("/api/auth/login", json={"username": "alice"}, headers=XHR)
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "VALIDATION_ERROR"


def test_login_locked_after_five_failures(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """连续 5 次失败后第 6 次返回 429 TOO_MANY_ATTEMPTS。"""
    reset_login_attempts()
    make_user(conn, "locky")
    for _ in range(5):
        response = client.post(
            "/api/auth/login",
            json={"username": "locky", "password": "WrongPass123"},
            headers=XHR,
        )
        assert response.status_code == 401
    blocked = client.post(
        "/api/auth/login",
        json={"username": "locky", "password": PASSWORD},
        headers=XHR,
    )
    assert blocked.status_code == 429
    assert blocked.get_json()["error"]["code"] == "TOO_MANY_ATTEMPTS"
    reset_login_attempts()


def test_me_requires_login(client: FlaskClient) -> None:
    """未登录访问 /api/auth/me 返回 401 JSON。"""
    response = client.get("/api/auth/me")
    assert response.status_code == 401
    assert response.get_json()["error"]["code"] == "UNAUTHORIZED"


def test_me_after_login(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """登录后 /api/auth/me 返回当前用户。"""
    make_user(conn, "alice")
    login(client, "alice")
    response = client.get("/api/auth/me")
    assert response.status_code == 200
    assert response.get_json()["data"]["user"]["username"] == "alice"


def test_register_creates_participant_and_logs_in(client: FlaskClient) -> None:
    """自助注册返回 201、自动登录,并带上 PARTICIPANT 角色。"""
    response = client.post(
        "/api/auth/register",
        json={"username": "newbie", "password": PASSWORD, "display_name": "新人"},
        headers=XHR,
    )
    assert response.status_code == 201
    payload = response.get_json()["data"]["user"]
    assert payload["display_name"] == "新人"
    assert payload["roles"] == ["PARTICIPANT"]
    assert client.get("/api/auth/me").status_code == 200


def test_register_duplicate_username_is_409(client: FlaskClient, conn: sqlite3.Connection) -> None:
    """重复用户名返回 409 USERNAME_TAKEN。"""
    make_user(conn, "alice")
    response = client.post(
        "/api/auth/register",
        json={"username": "alice", "password": PASSWORD},
        headers=XHR,
    )
    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "USERNAME_TAKEN"


def test_register_weak_password_is_400(client: FlaskClient) -> None:
    """弱密码(少于 8 位)返回 400。"""
    response = client.post(
        "/api/auth/register",
        json={"username": "weak", "password": "abc"},
        headers=XHR,
    )
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "VALIDATION_ERROR"


def test_logout_clears_session_and_writes_audit(
    client: FlaskClient,
    conn: sqlite3.Connection,
) -> None:
    """登出清空会话,并留下 LOGOUT 审计记录。"""
    user_id = make_user(conn, "alice")
    login(client, "alice")
    response = client.post("/api/auth/logout", headers=XHR)
    assert response.status_code == 200
    assert response.get_json()["data"] == {"ok": True}
    assert client.get("/api/auth/me").status_code == 401
    row = conn.execute(
        "SELECT action, object_type, object_id FROM operation_logs WHERE action = 'LOGOUT'"
    ).fetchone()
    assert row is not None
    assert int(row["object_id"]) == user_id
    assert row["object_type"] == "USER"


def test_write_without_csrf_header_is_403(client: FlaskClient) -> None:
    """缺少 X-Requested-With 且无同源 Origin 的写请求被 CSRF 拦截。"""
    response = client.post("/api/auth/login", json={"username": "alice", "password": PASSWORD})
    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "FORBIDDEN"


@pytest.mark.parametrize("path", ["/api/unknown", "/api/events/abc"])
def test_api_404_returns_json(client: FlaskClient, path: str) -> None:
    """API 上的未知路径/非法 id 返回 JSON 错误信封。"""
    response = client.get(path)
    assert response.status_code == 404
    assert response.get_json()["error"]["code"] == "NOT_FOUND"
