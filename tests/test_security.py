"""安全工具、登录态、CSRF 与开发者脚本的测试。"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from flask import Flask, session
from flask.testing import FlaskClient

from app.errors import AuthError, ForbiddenError
from app.models import CurrentUser
from app.repositories import users as users_repo
from app.security import (
    current_user,
    ensure_csrf,
    hash_password,
    login_required,
    login_session,
    logout_session,
    register_security,
    require_owner,
    require_role,
    roles_required,
    verify_password,
)

ROOT = Path(__file__).resolve().parent.parent
DEMO_PASSWORD = "Demo@12345"


def _create_user(
    conn: sqlite3.Connection,
    username: str = "alice",
    roles: tuple[str, ...] = ("PARTICIPANT",),
    display_name: str = "林小满",
) -> int:
    """创建带角色的测试用户并返回主键。"""
    row = users_repo.create(conn, username, hash_password(DEMO_PASSWORD), display_name)
    user_id = int(row["id"])
    for code in roles:
        users_repo.add_role(conn, user_id, code)
    return user_id


def _login(user_id: int, roles: list[str] | None = None) -> None:
    """在当前请求上下文内把测试用户写入 session。"""
    login_session(
        CurrentUser(id=user_id, display_name="林小满", roles=roles or ["PARTICIPANT"])
    )


def test_password_hash_roundtrip_and_salt() -> None:
    """哈希不可逆、正确密码通过、错误密码失败且每次盐不同。"""
    digest = hash_password(DEMO_PASSWORD)
    assert DEMO_PASSWORD not in digest
    assert digest.startswith("pbkdf2:sha256:600000$")
    assert verify_password(digest, DEMO_PASSWORD) is True
    assert verify_password(digest, "wrong-password") is False
    assert hash_password(DEMO_PASSWORD) != digest


def test_verify_password_tolerates_empty_and_broken_hash() -> None:
    """空哈希、空密码与损坏哈希都返回 False 而不抛异常。"""
    assert verify_password("", DEMO_PASSWORD) is False
    assert verify_password("pbkdf2:sha256:600000$abc$def", "") is False
    assert verify_password("not-a-valid-hash", DEMO_PASSWORD) is False
    assert verify_password("pbkdf2:sha256:600000$abc$def", DEMO_PASSWORD) is False


def test_current_user_none_without_session(app: Flask) -> None:
    """未登录时 current_user 返回 None。"""
    with app.test_request_context("/"):
        assert current_user() is None


def test_current_user_after_login_uses_database_roles(app: Flask, conn: sqlite3.Connection) -> None:
    """登录后返回带角色用户,角色以数据库为准。"""
    user_id = _create_user(conn, roles=("PARTICIPANT", "ORGANIZER"))
    with app.test_request_context("/"):
        login_session(
            CurrentUser(id=user_id, display_name="林小满", roles=["PARTICIPANT"])
        )
        assert session["uid"] == user_id
        actor = current_user()
        assert actor is not None
        assert (actor.id, actor.display_name) == (user_id, "林小满")
        assert actor.roles == ["ORGANIZER", "PARTICIPANT"]


def test_current_user_returns_none_when_user_deleted(
    app: Flask, conn: sqlite3.Connection
) -> None:
    """用户被删除后 current_user 返回 None 并清理 session。"""
    user_id = _create_user(conn, username="ghost")
    with app.test_request_context("/"):
        _login(user_id)
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        assert current_user() is None
        assert "uid" not in session


def test_logout_session_clears_state(app: Flask) -> None:
    """logout_session 清空 session。"""
    with app.test_request_context("/"):
        session["uid"] = 1
        session["roles"] = ["ADMIN"]
        logout_session()
        assert dict(session) == {}


def test_require_role_hit_miss_and_anonymous() -> None:
    """require_role 命中返回用户,无交集 403,未登录 401。"""
    actor = CurrentUser(id=1, display_name="组织者", roles=["ORGANIZER"])
    assert require_role(actor, "ADMIN", "ORGANIZER") is actor
    with pytest.raises(ForbiddenError) as excinfo:
        require_role(actor, "ADMIN")
    assert "平台管理员" in str(excinfo.value)
    with pytest.raises(AuthError):
        require_role(None, "ADMIN")


def test_require_owner_owner_admin_and_stranger() -> None:
    """属主与 ADMIN 放行,其他用户 403,未登录 401。"""
    owner = CurrentUser(id=1, display_name="组织者", roles=["ORGANIZER"])
    admin = CurrentUser(id=9, display_name="管理员", roles=["ADMIN"])
    stranger = CurrentUser(id=2, display_name="路人", roles=["PARTICIPANT"])
    assert require_owner(owner, 1) is owner
    assert require_owner(admin, 1) is admin
    with pytest.raises(ForbiddenError):
        require_owner(stranger, 1)
    with pytest.raises(AuthError):
        require_owner(None, 1)


def test_ensure_csrf_allows_ajax_header(app: Flask) -> None:
    """带 X-Requested-With: XMLHttpRequest 的 POST 放行。"""
    headers = {"X-Requested-With": "XMLHttpRequest"}
    with app.test_request_context("/api/events", method="POST", headers=headers):
        assert ensure_csrf() is None


def test_ensure_csrf_allows_same_origin(app: Flask) -> None:
    """同源 Origin 或 Referer 的 POST 放行。"""
    with app.test_request_context(
        "/api/events", method="POST", headers={"Origin": "http://localhost"}
    ):
        assert ensure_csrf() is None
    with app.test_request_context(
        "/api/events",
        method="POST",
        headers={"Referer": "http://localhost/events/1"},
    ):
        assert ensure_csrf() is None


def test_ensure_csrf_rejects_cross_origin(app: Flask) -> None:
    """跨源 Origin 且无 AJAX 头的 POST 抛 ForbiddenError。"""
    with app.test_request_context(
        "/api/events", method="POST", headers={"Origin": "http://evil.example"}
    ), pytest.raises(ForbiddenError, match="CSRF"):
        ensure_csrf()


def test_ensure_csrf_skips_safe_methods(app: Flask) -> None:
    """GET/HEAD/OPTIONS 即使跨源也放行。"""
    for method in ("GET", "HEAD", "OPTIONS"):
        with app.test_request_context(
            "/api/events", method=method, headers={"Origin": "http://evil.example"}
        ):
            assert ensure_csrf() is None


def test_login_required_rejects_anonymous(app: Flask) -> None:
    """未登录访问装饰视图抛 AuthError。"""

    @login_required
    def view() -> str:
        """测试视图。"""
        return "ok"

    with app.test_request_context("/"), pytest.raises(AuthError):
        view()


def test_login_required_calls_view_when_logged_in(
    app: Flask, conn: sqlite3.Connection
) -> None:
    """登录后装饰视图正常返回。"""

    @login_required
    def view() -> str:
        """测试视图。"""
        return "ok"

    user_id = _create_user(conn)
    with app.test_request_context("/"):
        _login(user_id)
        assert view() == "ok"


def test_roles_required_rejects_wrong_role(app: Flask, conn: sqlite3.Connection) -> None:
    """角色不符抛 ForbiddenError,命中时正常返回。"""
    user_id = _create_user(conn, roles=("PARTICIPANT",))
    participant_id = user_id

    @roles_required("ADMIN")
    def admin_view() -> str:
        """仅管理员视图。"""
        return "admin"

    @roles_required("PARTICIPANT", "ORGANIZER")
    def member_view() -> str:
        """参与者或组织者视图。"""
        return "member"

    with app.test_request_context("/"):
        _login(participant_id)
        with pytest.raises(ForbiddenError):
            admin_view()
        assert member_view() == "member"


def test_register_security_configures_hook(app: Flask, client: FlaskClient) -> None:
    """register_security 配置 Cookie 且对非安全方法执行 CSRF 校验。"""
    register_security(app)
    register_security(app)
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
    allowed = client.post(
        "/api/unknown", headers={"X-Requested-With": "XMLHttpRequest"}
    )
    assert allowed.status_code == 404
    # create_app 注册了 AppError 处理器,CSRF 拒绝会变成 403 响应而不是冒泡异常。
    denied = client.post("/api/unknown", headers={"Origin": "http://evil.example"})
    assert denied.status_code == 403
    assert denied.get_json()["error"]["code"] == "FORBIDDEN"
    assert client.get("/api/unknown").status_code == 404


def _script_env() -> dict[str, str]:
    """返回强制子进程使用 UTF-8 输出的环境变量。"""
    return {**os.environ, "PYTHONIOENCODING": "utf-8"}


def test_count_lines_script_runs() -> None:
    """count_lines.py 可执行并输出按目录汇总与总计。"""
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "count_lines.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=_script_env(),
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "合计" in result.stdout
    assert "| app/ |" in result.stdout
    assert "| tests/ |" in result.stdout


def _seed_ticket_data(
    conn: sqlite3.Connection,
    reserved: int,
    statuses: tuple[str, ...] = ("CONFIRMED", "NO_SHOW", "CANCELLED"),
) -> None:
    """插入一场活动、一个票种与若干报名,用于对账脚本冒烟。"""
    user_id = _create_user(conn, username="alice")
    cursor = conn.execute(
        """
        INSERT INTO events
            (organizer_id, title, type, city, venue, status, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (user_id, "对账测试活动", "音乐", "上海", "音乐厅", "PUBLISHED",
         "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
    )
    event_id = int(cursor.lastrowid)
    cursor = conn.execute(
        """
        INSERT INTO sessions
            (event_id, name, start_time, end_time, checkin_start, checkin_end,
             signup_deadline)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (event_id, "场次一", "2026-02-01T10:00:00Z", "2026-02-01T12:00:00Z",
         "2026-02-01T09:00:00Z", "2026-02-01T13:00:00Z", "2026-01-31T00:00:00Z"),
    )
    session_id = int(cursor.lastrowid)
    cursor = conn.execute(
        """
        INSERT INTO ticket_types (session_id, name, price_cents, quota, reserved)
        VALUES (?, ?, ?, ?, ?)
        """,
        (session_id, "早鸟票", 0, 5, reserved),
    )
    ticket_type_id = int(cursor.lastrowid)
    for index, status in enumerate(statuses):
        conn.execute(
            """
            INSERT INTO registrations
                (user_id, event_id, session_id, ticket_type_id, status,
                 idempotency_key, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, event_id, session_id, ticket_type_id, status,
             f"reconcile-key-{index}", "2026-01-15T00:00:00Z"),
        )


def _run_reconcile(app: Flask) -> subprocess.CompletedProcess[str]:
    """以子进程方式运行 reconcile.py,并注入当前测试数据库路径。"""
    env = {**_script_env(), "APP_DB": str(app.config["DB_PATH"])}
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "reconcile.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )


def test_reconcile_script_consistent_data_exits_zero(
    app: Flask, conn: sqlite3.Connection
) -> None:
    """reserved 与有效明细一致时退出码为 0。"""
    _seed_ticket_data(conn, reserved=2)
    result = _run_reconcile(app)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "全部一致" in result.stdout


def test_reconcile_script_reports_mismatch_exit_one(
    app: Flask, conn: sqlite3.Connection
) -> None:
    """reserved 与有效明细不一致时输出差异并退出码 1。"""
    _seed_ticket_data(conn, reserved=3, statuses=("CONFIRMED", "CANCELLED"))
    result = _run_reconcile(app)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "不一致" in result.stdout
    assert "早鸟票" in result.stdout
