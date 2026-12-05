"""检票接口:查询、核验、最近记录与爽约标记。"""

from __future__ import annotations

from typing import Any

from flask import Blueprint, request

from app.api import json_body, ok
from app.api.serializers import jsonable, recent_items
from app.db import get_db
from app.errors import ValidationError
from app.security import current_user, require_role
from app.services import audit_service
from app.services.checkin_service import CheckinService

checkin_bp = Blueprint("api_checkin", __name__)

RESULT_OK = "OK"


def _ticket_no(payload: dict[str, Any]) -> str:
    """读取并校验票号。"""
    value = str(payload.get("ticket_no") or "").strip()
    if not value:
        raise ValidationError("请输入票号")
    return value


def _session_id(payload: dict[str, Any]) -> int | None:
    """读取可选场次 id。"""
    value = payload.get("session_id")
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError("session_id 必须是整数") from exc


@checkin_bp.get("/checkin/lookup")
def lookup() -> Any:
    """只读查询票状态,不改数据。"""
    ticket_no = (request.args.get("ticket_no") or "").strip()
    if not ticket_no:
        raise ValidationError("请输入票号")
    raw_session = (request.args.get("session_id") or "").strip()
    session_id = int(raw_session) if raw_session.isdigit() else None
    operator = require_role(current_user(), "INSPECTOR", "ADMIN")
    return ok(jsonable(CheckinService().lookup(operator, ticket_no, session_id)))


@checkin_bp.post("/checkin/verify")
def verify() -> Any:
    """核验票券:成功写核验记录;业务失败返回 200 + result 并记失败审计。"""
    payload = json_body()
    ticket_no = _ticket_no(payload)
    session_id = _session_id(payload)
    operator = require_role(current_user(), "INSPECTOR", "ADMIN")
    result = CheckinService().verify(operator, ticket_no, session_id)
    if result.get("result") != RESULT_OK:
        audit_service.log(
            get_db(),
            operator,
            "CHECKIN_FAIL",
            "TICKET",
            object_id=_ticket_id(result),
            result=audit_service.RESULT_FAILURE,
            detail=f"票号 {ticket_no} 核验失败: {result.get('result')}",
        )
    return ok(jsonable(result))


def _ticket_id(result: dict[str, Any]) -> int | None:
    """从核验结果里取票券主键,缺失时返回 None。"""
    ticket = result.get("ticket")
    if isinstance(ticket, dict) and ticket.get("id") is not None:
        return int(ticket["id"])
    return None


@checkin_bp.get("/checkin/recent")
def recent() -> Any:
    """最近核验记录,仅返回本人被授权的场次。"""
    raw_limit = (request.args.get("limit") or "").strip()
    limit = int(raw_limit) if raw_limit.isdigit() else 20
    operator = require_role(current_user(), "INSPECTOR", "ADMIN")
    return ok({"items": recent_items(CheckinService().recent(operator, limit))})


@checkin_bp.post("/checkin/no-show")
def mark_no_show() -> Any:
    """把已过检票窗口且未核验的票标记为爽约,需要管理员。"""
    actor = current_user()
    require_role(actor, "ADMIN")
    count = CheckinService().mark_no_show()
    return ok({"marked": count})
