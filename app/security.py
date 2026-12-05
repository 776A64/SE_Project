"""密码哈希、登录态、角色/属主校验与 CSRF 防护。

服务层不依赖 Flask,通过 ``actor`` 参数接收登录态;API 层用 ``current_user()``
从 session 还原用户,用 ``login_required`` / ``roles_required`` 做入口校验。
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from urllib.parse import urlsplit

from flask import Flask, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from app.db import get_db
from app.errors import AuthError, ForbiddenError
from app.models import ROLE_LABELS, CurrentUser
from app.repositories import users as users_repo

PASSWORD_HASH_METHOD = "pbkdf2:sha256:600000"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_EXTENSION_KEY = "app_security"


def hash_password(password: str) -> str:
    """使用 PBKDF2-SHA256(600000 次迭代)生成密码哈希。"""
    return generate_password_hash(password, method=PASSWORD_HASH_METHOD)


def verify_password(password_hash: str, password: str) -> bool:
    """校验明文密码与哈希是否匹配;空哈希、空密码或损坏哈希返回 False。"""
    if not password_hash or not password:
        return False
    try:
        return check_password_hash(password_hash, password)
    except (TypeError, ValueError):
        return False


def current_user() -> CurrentUser | None:
    """从 session["uid"] 还原当前用户;未登录或用户已删除时返回 None。"""
    user_id = session.get("uid")
    if user_id is None:
        return None
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        session.clear()
        return None
    connection = get_db()
    row = users_repo.get(connection, uid)
    if row is None:
        session.clear()
        return None
    roles = users_repo.list_roles(connection, uid)
    return CurrentUser(
        id=int(row["id"]),
        display_name=str(row["display_name"]),
        roles=roles,
    )


def login_session(user: CurrentUser) -> None:
    """把登录用户写入 session(uid 与 roles)。"""
    session["uid"] = user.id
    session["roles"] = list(user.roles)


def logout_session() -> None:
    """清空 session,完成退出登录。"""
    session.clear()


def require_role(actor: CurrentUser | None, *codes: str) -> CurrentUser:
    """要求用户拥有任一指定角色并返回该用户;未登录抛 401,不符抛 403。"""
    if actor is None:
        raise AuthError()
    if not codes:
        return actor
    if any(actor.has_role(code) for code in codes):
        return actor
    labels = "、".join(ROLE_LABELS.get(code, code) for code in codes)
    raise ForbiddenError(f"需要以下角色之一: {labels}")


def require_owner(actor: CurrentUser | None, owner_id: int) -> CurrentUser:
    """要求用户是资源属主或 ADMIN;未登录抛 401,越权抛 403。"""
    if actor is None:
        raise AuthError()
    if actor.id == owner_id or actor.has_role("ADMIN"):
        return actor
    raise ForbiddenError("无权操作他人的数据")


def login_required[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    """装饰视图:未登录时抛 AuthError,由上层统一转 401。"""

    @functools.wraps(view)
    def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
        """校验登录态后调用原视图。"""
        if current_user() is None:
            raise AuthError()
        return view(*args, **kwargs)

    return wrapped


def roles_required[**P, R](*codes: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """装饰视图:要求当前用户拥有任一角色,否则由 require_role 抛 403。"""

    def decorator(view: Callable[P, R]) -> Callable[P, R]:
        """为视图套上角色校验。"""

        @functools.wraps(view)
        def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
            """校验角色后调用原视图。"""
            require_role(current_user(), *codes)
            return view(*args, **kwargs)

        return wrapped

    return decorator


def _host_key(url: str) -> str:
    """把 URL 归一化为 host[:port],忽略默认端口与大小写;非法 URL 返回空串。"""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if not host:
        return ""
    try:
        port = parts.port
    except ValueError:
        return ""
    default_port = (parts.scheme == "http" and port == 80) or (
        parts.scheme == "https" and port == 443
    )
    return host if port is None or default_port else f"{host}:{port}"


def ensure_csrf() -> None:
    """非安全方法校验 CSRF:认可 X-Requested-With 或同源 Origin/Referer。"""
    if request.method in SAFE_METHODS:
        return
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return
    expected = _host_key(request.host_url)
    for header in ("Origin", "Referer"):
        value = request.headers.get(header)
        if value and expected and _host_key(value) == expected:
            return
    raise ForbiddenError("CSRF 校验失败")


def register_security(app: Flask) -> None:
    """配置会话 Cookie 并注册 CSRF before_request 钩子(可重复调用)。"""
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    if not app.config.get("SESSION_COOKIE_SAMESITE"):
        app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    if app.extensions.get(_EXTENSION_KEY):
        return
    app.extensions[_EXTENSION_KEY] = True
    app.before_request(ensure_csrf)
