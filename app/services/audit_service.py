"""审计日志服务:成功写操作同事务落库,查询仅管理员可用。"""

from __future__ import annotations

import sqlite3
from typing import Any

from app.models import CurrentUser
from app.repositories import logs as log_repo
from app.security import require_role
from app.services.common import Service, page_payload, text_field
from app.validators import normalize_page

RESULT_SUCCESS = "SUCCESS"
RESULT_FAILURE = "FAILURE"
# 历史调用点多用“动词_对象”，对外统一为“对象_动词”，日志筛选与演示数据共用一套名字。
ACTION_ALIASES: dict[str, str] = {
    "CREATE_EVENT": "EVENT_CREATE",
    "UPDATE_EVENT": "EVENT_UPDATE",
    "SUBMIT_EVENT": "EVENT_SUBMIT",
    "WITHDRAW_EVENT": "EVENT_WITHDRAW",
    "APPROVE_EVENT": "EVENT_APPROVE",
    "REJECT_EVENT": "EVENT_REJECT",
    "CANCEL_EVENT": "EVENT_CANCEL",
    "CREATE_REGISTRATION": "REGISTRATION_CREATE",
    "CONFIRM_REGISTRATION": "REGISTRATION_CONFIRM",
    "CANCEL_REGISTRATION": "REGISTRATION_CANCEL",
    "EXPIRE_REGISTRATION": "REGISTRATION_EXPIRE",
    "JOIN_WAITLIST": "WAITLIST_JOIN",
    "CANCEL_WAITLIST": "WAITLIST_CANCEL",
    "PROMOTE_WAITLIST": "WAITLIST_PROMOTE",
    "CHECKIN": "CHECKIN_VERIFY",
    "MARK_NO_SHOW": "CHECKIN_NO_SHOW",
    "REGISTER_USER": "USER_REGISTER",
}


def canonical_action(action: str) -> str:
    """把历史动词前缀写法归一为对象_动作。"""
    return ACTION_ALIASES.get(action, action)


class AuditService(Service):
    """操作日志的写入与检索。"""

    def log(  # pylint: disable=too-many-arguments
        self,
        conn: sqlite3.Connection,
        actor: CurrentUser | None,
        action: str,
        object_type: str,
        *,
        object_id: int | None = None,
        before_status: str | None = None,
        after_status: str | None = None,
        result: str = RESULT_SUCCESS,
        detail: str = "",
        request_id: str = "",
    ) -> None:
        """写入一条审计日志;写入失败向上抛出以回滚业务事务。"""
        actor_role = "SYSTEM"
        actor_id = None
        if actor is not None:
            actor_id = actor.id
            actor_role = actor.roles[0] if actor.roles else "PARTICIPANT"
        payload = {
            "actor_id": actor_id,
            "actor_role": actor_role,
            "object_type": text_field(object_type, "对象类型", 1, 40),
            "object_id": object_id,
            "action": canonical_action(text_field(action, "操作类型", 1, 60)),
            "before_status": before_status,
            "after_status": after_status,
            "result": result if result in (RESULT_SUCCESS, RESULT_FAILURE) else RESULT_SUCCESS,
            "detail": detail[:2000] if detail else "",
            "request_id": request_id[:64] if request_id else None,
        }
        log_repo.insert(conn, payload)

    def query(
        self,
        actor: CurrentUser | None,
        filters: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """按条件分页查询日志(仅 ADMIN)。"""
        require_role(actor, "ADMIN")
        params = dict(filters or {})
        conn = self._db()
        rows, total = log_repo.query(conn, params)
        page, page_size = normalize_page(params.get("page"), params.get("page_size"))
        return page_payload([dict(row) for row in rows], total, page, page_size)


def log(  # pylint: disable=too-many-arguments
    conn: sqlite3.Connection,
    actor: CurrentUser | None,
    action: str,
    object_type: str,
    *,
    object_id: int | None = None,
    before_status: str | None = None,
    after_status: str | None = None,
    result: str = RESULT_SUCCESS,
    detail: str = "",
    request_id: str = "",
) -> None:
    """模块级别名,便于各服务在事务内直接调用。"""
    AuditService().log(
        conn,
        actor,
        action,
        object_type,
        object_id=object_id,
        before_status=before_status,
        after_status=after_status,
        result=result,
        detail=detail,
        request_id=request_id,
    )


__all__ = ["RESULT_FAILURE", "RESULT_SUCCESS", "AuditService", "log"]
