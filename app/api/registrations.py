"""报名、票券与候补接口:下单、确认、取消、我的票券与二维码。"""

from __future__ import annotations

from collections.abc import Mapping
from io import BytesIO
from typing import Any

import segno
from flask import Blueprint, Response, send_file

from app.api import json_body, ok, optional_body, require_int
from app.api.serializers import jsonable, registration_items, ticket_items, waitlist_items
from app.db import get_db
from app.errors import AuthError, ForbiddenError, NotFoundError
from app.repositories import registrations as reg_repo
from app.repositories import tickets as ticket_repo
from app.security import current_user
from app.services.registration_service import RegistrationService
from app.services.waitlist_service import WaitlistService

reg_bp = Blueprint("api_registrations", __name__)


def _actor() -> Any:
    """取当前用户,未登录抛 401。"""
    actor = current_user()
    if actor is None:
        raise AuthError()
    return actor


@reg_bp.post("/registrations")
def create_registration() -> Any:
    """占位下单:创建 PENDING 报名,幂等键重复时返回原记录。"""
    payload = json_body()
    service = RegistrationService()
    row, created = service.create(
        _actor(),
        require_int(payload, "session_id"),
        require_int(payload, "ticket_type_id"),
        payload.get("idempotency_key"),
    )
    return ok({"registration": jsonable(row)}, 201 if created else 200)


@reg_bp.post("/registrations/<int:registration_id>/confirm")
def confirm_registration(registration_id: int) -> Any:
    """确认报名并出票;重复确认返回同一张票。"""
    return ok(jsonable(RegistrationService().confirm(_actor(), registration_id)))


@reg_bp.post("/registrations/<int:registration_id>/cancel")
def cancel_registration(registration_id: int) -> Any:
    """取消报名,释放名额并触发候补递补。"""
    payload = optional_body()
    return ok(
        jsonable(RegistrationService().cancel(_actor(), registration_id, payload.get("reason")))
    )


@reg_bp.get("/registrations/mine")
def my_registrations() -> Any:
    """我的报名列表,含 event/session/ticket_type/ticket 嵌套。"""
    rows = RegistrationService().mine(_actor())
    return ok({"items": registration_items(rows)})


@reg_bp.get("/tickets/mine")
def my_tickets() -> Any:
    """我的票券列表(票卡展示字段已展开)。"""
    return ok({"items": ticket_items(_actor().id)})


@reg_bp.get("/tickets/<int:ticket_id>/qrcode")
def ticket_qrcode(ticket_id: int) -> Response:
    """生成票券二维码 PNG;仅本人或 ADMIN/INSPECTOR 可读。"""
    actor = _actor()
    conn = get_db()
    ticket = ticket_repo.get(conn, ticket_id)
    if ticket is None:
        raise NotFoundError("票券不存在")
    registration = reg_repo.get(conn, int(ticket["registration_id"]))
    owned = registration is not None and int(registration["user_id"]) == actor.id
    if not owned and not (actor.has_role("ADMIN") or actor.has_role("INSPECTOR")):
        raise ForbiddenError("无权查看该票券")
    buffer = BytesIO()
    segno.make(str(ticket["qr_token"])).save(buffer, kind="png", scale=6, border=2)
    buffer.seek(0)
    return send_file(buffer, mimetype="image/png")


@reg_bp.get("/waitlist/mine")
def my_waitlist() -> Any:
    """我的候补记录,补齐活动/场次/票种名称。"""
    return ok({"items": waitlist_items(WaitlistService().mine(_actor()))})


@reg_bp.post("/waitlist")
def join_waitlist() -> Any:
    """加入候补;该票种仍有余票时报 409,重复加入返回原记录(200)。"""
    payload = json_body()
    session_id = require_int(payload, "session_id")
    ticket_type_id = require_int(payload, "ticket_type_id")
    service = WaitlistService()
    actor = _actor()
    existed = _active_entry(service.mine(actor), session_id, ticket_type_id)
    row = service.join(actor, session_id, ticket_type_id)
    return ok({"waitlist": jsonable(row)}, 200 if existed else 201)


def _active_entry(
    rows: list[Mapping[str, Any]],
    session_id: int,
    ticket_type_id: int,
) -> Mapping[str, Any] | None:
    """在同一场次与票种下查找仍排队中的候补记录。"""
    for item in rows:
        same_slot = (
            int(item["session_id"]) == session_id
            and int(item["ticket_type_id"]) == ticket_type_id
        )
        if same_slot and str(item["status"]) == "WAITING":
            return item
    return None


@reg_bp.delete("/waitlist/<int:waitlist_id>")
def cancel_waitlist(waitlist_id: int) -> Any:
    """退出候补。"""
    WaitlistService().cancel(_actor(), waitlist_id)
    return ok({"ok": True})
