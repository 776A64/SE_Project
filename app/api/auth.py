"""认证接口:登录、登出、注册、当前用户。"""

from __future__ import annotations

from typing import Any

from flask import Blueprint

from app.api import json_body, ok
from app.api.serializers import user_payload
from app.db import get_db
from app.errors import AuthError
from app.models import CurrentUser
from app.security import current_user, login_session, logout_session
from app.services import audit_service
from app.services.auth_service import AuthService

auth_bp = Blueprint("api_auth", __name__)


def _session_user(user: Any, roles: list[str]) -> CurrentUser:
    """把服务层用户转成写入会话的当前用户。"""
    return CurrentUser(id=user.id, display_name=user.display_name, roles=list(roles))


@auth_bp.post("/auth/login")
def login() -> Any:
    """校验用户名密码并写入会话,返回当前用户与角色。"""
    payload = json_body()
    service = AuthService()
    user = service.authenticate(
        str(payload.get("username") or ""), str(payload.get("password") or "")
    )
    roles = service.roles_of(user.id)
    login_session(_session_user(user, roles))
    return ok({"user": user_payload(user, roles)})


@auth_bp.post("/auth/logout")
def logout() -> Any:
    """写登出审计并清空会话。"""
    actor = current_user()
    if actor is not None:
        audit_service.log(
            get_db(),
            actor,
            "LOGOUT",
            "USER",
            object_id=actor.id,
            detail="退出登录",
        )
    logout_session()
    return ok({"ok": True})


@auth_bp.post("/auth/register")
def register() -> Any:
    """注册参与者账号,成功后直接登录。"""
    payload = json_body()
    service = AuthService()
    user = service.register_participant(
        str(payload.get("username") or ""),
        str(payload.get("password") or ""),
        str(payload.get("display_name") or "").strip() or None,
        str(payload.get("phone") or "").strip() or None,
    )
    roles = service.roles_of(user.id)
    login_session(_session_user(user, roles))
    return ok({"user": user_payload(user, roles)}, 201)


@auth_bp.get("/auth/me")
def me() -> Any:
    """返回当前登录用户;未登录时抛 AuthError 由全局处理器转 401。"""
    actor = current_user()
    if actor is None:
        raise AuthError()
    user = AuthService().get_user(actor.id)
    return ok({"user": user_payload(user, actor.roles)})
