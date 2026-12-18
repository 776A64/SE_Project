"""活动接口:检索、详情、余票、状态流转、统计与导出。"""

from __future__ import annotations

from io import BytesIO
from typing import Any

from flask import Blueprint, Response, request, send_file

from app.api import json_body, ok, optional_body
from app.api.serializers import jsonable, organizer_item
from app.db import get_db
from app.errors import ValidationError
from app.repositories import events as event_repo
from app.security import current_user, require_role
from app.services import audit_service
from app.services.event_service import EventService
from app.services.export_service import ExportService
from app.services.query_service import QueryService
from app.services.stats_service import StatsService

event_bp = Blueprint("api_events", __name__)

ADMIN_STATUSES = frozenset({"DRAFT", "PENDING_REVIEW", "PUBLISHED", "REJECTED", "CANCELLED"})
MAX_LIST = 100


def _search_filters() -> dict[str, Any]:
    """把查询串收敛成 QueryService.search 认识的过滤字典。"""
    args = request.args
    filters: dict[str, Any] = {}
    for key in ("keyword", "city", "type", "date_from", "date_to", "sort"):
        value = (args.get(key) or "").strip()
        if value:
            filters[key] = value
    has_tickets = (args.get("has_tickets") or "").strip()
    if has_tickets:
        filters["has_tickets"] = has_tickets
    for key in ("page", "page_size"):
        value = (args.get(key) or "").strip()
        if value.isdigit():
            filters[key] = int(value)
    return filters


def _detail(event_id: int) -> Any:
    """返回活动详情信封。"""
    return ok(jsonable(QueryService().detail(event_id, current_user())))


def _transition(method: str, event_id: int, *args: Any) -> Any:
    """调用活动状态流转服务方法并返回新的详情。"""
    handler = getattr(EventService(), method)
    return ok(jsonable(handler(current_user(), event_id, *args)))


def _list_limit(default: int) -> int:
    """读取列表条数上限。"""
    value = (request.args.get("page_size") or request.args.get("limit") or "").strip()
    if not value.isdigit():
        return default
    return max(1, min(int(value), MAX_LIST))


@event_bp.get("/events")
def list_events() -> Any:
    """公开活动检索:关键字、类型、城市、日期与排序。"""
    page = jsonable(QueryService().search(_search_filters()))
    for item in page["items"]:
        item.setdefault("min_price_cents", item.get("min_price"))
    return ok(page)


@event_bp.get("/events/<int:event_id>")
def get_event(event_id: int) -> Any:
    """活动详情:未发布活动仅主办方与管理员可见。"""
    return _detail(event_id)


@event_bp.get("/events/<int:event_id>/availability")
def get_availability(event_id: int) -> Any:
    """活动余票:可按 session_id 只看某个场次。"""
    session_id = (request.args.get("session_id") or "").strip()
    selected = int(session_id) if session_id.isdigit() else None
    return ok(jsonable(QueryService().availability(event_id, selected, current_user())))


@event_bp.post("/events")
def create_event() -> Any:
    """新建活动(草稿),需要 ORGANIZER 角色。"""
    payload = json_body()
    detail = EventService().create(current_user(), payload)
    return ok(jsonable(detail), 201)


@event_bp.put("/events/<int:event_id>")
def update_event(event_id: int) -> Any:
    """编辑活动,expected_version 不一致时报 409。"""
    payload = json_body()
    return ok(jsonable(EventService().update(current_user(), event_id, payload)))


@event_bp.post("/events/<int:event_id>/submit")
def submit_event(event_id: int) -> Any:
    """提交审核。"""
    return _transition("submit", event_id)


@event_bp.post("/events/<int:event_id>/withdraw")
def withdraw_event(event_id: int) -> Any:
    """撤回审核,恢复草稿。"""
    return _transition("withdraw", event_id)


@event_bp.post("/admin/events/<int:event_id>/approve")
def approve_event(event_id: int) -> Any:
    """审核通过,需要 ADMIN。"""
    return _transition("approve", event_id)


@event_bp.post("/admin/events/<int:event_id>/reject")
def reject_event(event_id: int) -> Any:
    """审核驳回,需要 ADMIN 与驳回理由。"""
    payload = json_body()
    return _transition("reject", event_id, payload.get("reason"))


@event_bp.post("/events/<int:event_id>/cancel")
def cancel_event(event_id: int) -> Any:
    """取消活动,可附原因。"""
    payload = optional_body()
    return _transition("cancel", event_id, payload.get("reason"))


@event_bp.get("/events/<int:event_id>/stats")
def event_stats(event_id: int) -> Any:
    """活动统计总览:场次、票种、报名、趋势与票种分布。"""
    return ok(jsonable(StatsService().overview(current_user(), event_id)))


@event_bp.get("/events/<int:event_id>/export.csv")
def export_event_registrations(event_id: int) -> Response:
    """导出报名明细 CSV(UTF-8 BOM),并写 EXPORT_CSV 审计。"""
    actor = current_user()
    filename, csv_text, row_count = ExportService().registrations_csv(actor, event_id)
    audit_service.log(
        get_db(),
        actor,
        "EXPORT_CSV",
        "EVENT",
        object_id=event_id,
        detail=f"导出 {row_count} 行",
    )
    return send_file(
        BytesIO(csv_text.encode("utf-8")),
        mimetype="text/csv; charset=utf-8",
        as_attachment=True,
        download_name=filename,
    )


@event_bp.get("/organizer/events")
def organizer_events() -> Any:
    """主办方活动列表:全部状态,按更新时间倒序。"""
    actor = current_user()
    require_role(actor, "ORGANIZER")
    rows = event_repo.list_by_organizer(get_db(), actor.id, limit=_list_limit(50))
    return ok({"items": [organizer_item(row, actor) for row in rows], "total": len(rows)})


@event_bp.get("/admin/events")
def admin_events() -> Any:
    """待审/按状态筛选的活动列表,需要 ADMIN。"""
    actor = current_user()
    require_role(actor, "ADMIN")
    status_value = (request.args.get("status") or "PENDING_REVIEW").strip().upper()
    if status_value not in ADMIN_STATUSES:
        raise ValidationError(f"不支持的状态: {status_value}")
    rows = event_repo.list_by_status(get_db(), status_value, limit=_list_limit(50))
    return ok({"items": [organizer_item(row, actor) for row in rows], "total": len(rows)})
