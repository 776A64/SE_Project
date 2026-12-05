"""管理端接口:操作日志查询。"""

from __future__ import annotations

from typing import Any

from flask import Blueprint, request

from app.api import ok
from app.api.serializers import jsonable
from app.errors import ValidationError
from app.security import current_user
from app.services.audit_service import AuditService

admin_bp = Blueprint("api_admin", __name__)


def _filters() -> dict[str, Any]:
    """把查询串收敛成日志查询过滤字典。"""
    args = request.args
    filters: dict[str, Any] = {}
    for key in ("date_from", "date_to", "action", "object_type"):
        value = (args.get(key) or "").strip()
        if value:
            filters[key] = value
    actor_id = (args.get("actor_id") or "").strip()
    if actor_id:
        if not actor_id.isdigit():
            raise ValidationError("actor_id 必须是整数")
        filters["actor_id"] = int(actor_id)
    for key in ("page", "page_size"):
        value = (args.get(key) or "").strip()
        if value.isdigit():
            filters[key] = int(value)
    return filters


@admin_bp.get("/logs")
def list_logs() -> Any:
    """按时间、操作人、动作、对象类型分页查询操作日志(仅 ADMIN)。"""
    payload = AuditService().query(current_user(), _filters())
    return ok(jsonable(payload))
