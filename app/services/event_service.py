"""活动服务:创建/修改(乐观锁)/审核/取消与状态机。"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Mapping
from typing import Any

from app import clock
from app.errors import (
    ConflictError,
    StateConflictError,
    ValidationError,
)
from app.models import CurrentUser
from app.repositories import events as event_repo
from app.repositories import registrations as reg_repo
from app.repositories import tickets as ticket_repo
from app.repositories import waitlist as waitlist_repo
from app.services import audit_service
from app.services.common import (
    Service,
    as_iso,
    get_event,
    int_field,
    optional_text,
    parse_time,
    require_role_of,
    require_self,
    text_field,
)
from app.services.query_service import EventDetail, QueryService
from app.services.registration_service import RegistrationService

_EDITABLE_STATUSES = frozenset({"DRAFT", "REJECTED", "PUBLISHED"})
_SESSION_TIME_FIELDS = ("start_time", "end_time", "checkin_start", "checkin_end", "signup_deadline")
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _color(value: Any) -> str:
    """校验封面颜色,缺省返回主题蓝。"""
    if value is None:
        return "#1d4ed8"
    text = optional_text(value, "封面颜色", 7)
    if text is None or not _COLOR_RE.fullmatch(text):
        raise ValidationError("封面颜色需为 #RRGGBB 格式")
    return text


def _event_fields(payload: Mapping[str, Any]) -> dict[str, Any]:
    """校验并归一化活动主体字段(创建用,全部必填)。"""
    return {
        "title": text_field(payload.get("title"), "活动标题", 1, 80),
        "type": text_field(payload.get("type"), "活动类型", 1, 20),
        "city": text_field(payload.get("city"), "城市", 1, 40),
        "venue": text_field(payload.get("venue"), "场馆", 1, 80),
        "description": optional_text(payload.get("description"), "活动介绍", 2000) or "",
        "cover_color": _color(payload.get("cover_color")),
        "promo_paid": int_field(payload.get("promo_paid", 0), "推广标记", 0, 1),
    }


def _ticket_type_payload(raw: Any, index: int, session_label: str) -> dict[str, Any]:
    """校验单个票种。"""
    if not isinstance(raw, Mapping):
        raise ValidationError(f"{session_label}第 {index} 个票种格式不正确")
    result = {
        "name": text_field(raw.get("name"), f"{session_label}第 {index} 个票种名称", 1, 40),
        "price_cents": int_field(raw.get("price_cents"), "票价(分)", 0, 10_000_000),
        "quota": int_field(raw.get("quota"), "票种名额", 1, 100_000),
    }
    raw_id = raw.get("id")
    if raw_id is not None:
        if isinstance(raw_id, bool) or not isinstance(raw_id, int):
            raise ValidationError("票种 id 必须是整数")
        result["id"] = raw_id
    return result


def _session_payload(raw: Any, index: int) -> dict[str, Any]:
    """校验单个场次及其票种,时间统一归一为 UTC ISO。"""
    label = f"第 {index} 个场次"
    if not isinstance(raw, Mapping):
        raise ValidationError(f"{label}格式不正确")
    start = parse_time(raw.get("start_time"), f"{label}开始时间")
    end = parse_time(raw.get("end_time"), f"{label}结束时间")
    checkin_start = parse_time(raw.get("checkin_start"), f"{label}检票开始时间")
    checkin_end = parse_time(raw.get("checkin_end"), f"{label}检票结束时间")
    deadline = parse_time(raw.get("signup_deadline"), f"{label}报名截止时间")
    if end <= start:
        raise ValidationError(f"{label}结束时间必须晚于开始时间")
    if checkin_end <= checkin_start:
        raise ValidationError(f"{label}检票结束时间必须晚于检票开始时间")
    if deadline > start:
        raise ValidationError(f"{label}报名截止时间不能晚于场次开始时间")
    types_raw = raw.get("ticket_types")
    if not isinstance(types_raw, (list, tuple)) or not types_raw:
        raise ValidationError(f"{label}至少需要 1 个票种")
    if len(types_raw) > 10:
        raise ValidationError(f"{label}票种不能超过 10 个")
    result: dict[str, Any] = {
        "name": text_field(raw.get("name"), f"{label}名称", 1, 40),
        "start_time": clock.to_iso(start),
        "end_time": clock.to_iso(end),
        "checkin_start": clock.to_iso(checkin_start),
        "checkin_end": clock.to_iso(checkin_end),
        "signup_deadline": clock.to_iso(deadline),
        "ticket_types": [
            _ticket_type_payload(item, position, label)
            for position, item in enumerate(types_raw, start=1)
        ],
    }
    raw_id = raw.get("id")
    if raw_id is not None:
        if isinstance(raw_id, bool) or not isinstance(raw_id, int):
            raise ValidationError("场次 id 必须是整数")
        result["id"] = raw_id
    return result


def _sessions(payload: Any) -> list[dict[str, Any]]:
    """校验场次列表(至少 1 个、最多 20 个)。"""
    if not isinstance(payload, (list, tuple)) or not payload:
        raise ValidationError("至少需要 1 个场次")
    if len(payload) > 20:
        raise ValidationError("场次不能超过 20 个")
    return [_session_payload(item, index) for index, item in enumerate(payload, start=1)]


def _partial_event_fields(payload: Mapping[str, Any]) -> dict[str, Any]:
    """校验更新请求中出现的活动字段(部分更新)。"""
    fields: dict[str, Any] = {}
    if "title" in payload:
        fields["title"] = text_field(payload.get("title"), "活动标题", 1, 80)
    if "type" in payload:
        fields["type"] = text_field(payload.get("type"), "活动类型", 1, 20)
    if "city" in payload:
        fields["city"] = text_field(payload.get("city"), "城市", 1, 40)
    if "venue" in payload:
        fields["venue"] = text_field(payload.get("venue"), "场馆", 1, 80)
    if "description" in payload:
        fields["description"] = optional_text(payload.get("description"), "活动介绍", 2000) or ""
    if "cover_color" in payload:
        fields["cover_color"] = _color(payload.get("cover_color"))
    if "promo_paid" in payload:
        fields["promo_paid"] = int_field(payload.get("promo_paid"), "推广标记", 0, 1)
    return fields


class EventService(Service):
    """活动生命周期与审核状态机。"""

    def create(self, actor: CurrentUser | None, payload: Mapping[str, Any]) -> EventDetail:
        """创建草稿活动,场次与票种在同一事务内嵌套写入。"""
        user = require_role_of(actor, "ORGANIZER")
        if not isinstance(payload, Mapping):
            raise ValidationError("请求体格式不正确")
        data = _event_fields(payload)
        sessions = _sessions(payload.get("sessions"))
        with self._write() as conn:
            row = event_repo.insert(conn, user.id, data)
            event_id = int(row["id"])
            for session in sessions:
                body = {key: session[key] for key in ("name", *_SESSION_TIME_FIELDS)}
                session_row = event_repo.insert_session(conn, event_id, body)
                for item in session["ticket_types"]:
                    event_repo.insert_ticket_type(
                        conn,
                        int(session_row["id"]),
                        item["name"],
                        item["price_cents"],
                        item["quota"],
                    )
            audit_service.log(
                conn,
                user,
                "CREATE_EVENT",
                "EVENT",
                object_id=event_id,
                after_status="DRAFT",
                detail=f"创建活动:{data['title']}",
            )
        return self.get_visible(event_id, user)

    def update(  # pylint: disable=too-many-locals,too-many-branches
        self,
        actor: CurrentUser | None,
        event_id: int,
        payload: Mapping[str, Any],
    ) -> EventDetail:
        """修改活动;关键字段变更时退回待审核并暂停新报名(A-02)。"""
        user = require_role_of(actor, "ORGANIZER")
        if not isinstance(payload, Mapping):
            raise ValidationError("请求体格式不正确")
        with self._write() as conn:
            row = get_event(conn, event_id)
            require_self(user, int(row["organizer_id"]))
            status = str(row["status"])
            if status not in _EDITABLE_STATUSES:
                raise StateConflictError("当前状态不可修改,请先撤回或等待审核结束")
            sessions = event_repo.list_sessions(conn, event_id)
            if status == "PUBLISHED" and (
                not sessions or str(sessions[-1]["end_time"]) <= as_iso()
            ):
                raise StateConflictError("活动已结束,不可修改")
            expected = payload.get("expected_version")
            if expected is not None:
                if isinstance(expected, bool) or not isinstance(expected, int):
                    raise ValidationError("expected_version 必须是整数")
                if expected != int(row["version"]):
                    raise ConflictError("活动已被他人修改,请刷新后重试", code="VERSION_CONFLICT")
            fields = _partial_event_fields(payload)
            critical = False
            if "sessions" in payload:
                critical = self._apply_sessions(conn, event_id, _sessions(payload.get("sessions")))
            new_status = "PENDING_REVIEW" if critical and status == "PUBLISHED" else status
            fields["status"] = new_status
            if new_status == "PENDING_REVIEW":
                fields["reject_reason"] = None
            try:
                event_repo.update(conn, event_id, int(row["version"]), fields)
            except StateConflictError as exc:
                raise ConflictError("活动已被他人修改,请刷新后重试", code="VERSION_CONFLICT") from exc
            detail = f"修改活动:{fields.get('title', row['title'])}"
            if critical:
                detail = f"{detail};关键字段变更,状态 {status}→{new_status}"
            audit_service.log(
                conn,
                user,
                "UPDATE_EVENT",
                "EVENT",
                object_id=event_id,
                before_status=status,
                after_status=new_status,
                detail=detail,
            )
        return self.get_visible(event_id, user)

    def submit(self, actor: CurrentUser | None, event_id: int) -> EventDetail:
        """提交审核:仅草稿或已驳回活动。"""
        user = require_role_of(actor, "ORGANIZER")
        with self._write() as conn:
            row = get_event(conn, event_id)
            require_self(user, int(row["organizer_id"]))
            status = str(row["status"])
            if status not in ("DRAFT", "REJECTED"):
                raise StateConflictError("仅草稿或已驳回的活动可以提交审核")
            self._transition(conn, event_id, int(row["version"]), "PENDING_REVIEW", status, {
                "submitted_at": as_iso(),
                "reject_reason": None,
            })
            audit_service.log(
                conn,
                user,
                "SUBMIT_EVENT",
                "EVENT",
                object_id=event_id,
                before_status=status,
                after_status="PENDING_REVIEW",
                detail="提交活动审核",
            )
        return self.get_visible(event_id, user)

    def withdraw(self, actor: CurrentUser | None, event_id: int) -> EventDetail:
        """撤回审核中的活动,回到草稿。"""
        user = require_role_of(actor, "ORGANIZER")
        with self._write() as conn:
            row = get_event(conn, event_id)
            require_self(user, int(row["organizer_id"]))
            if str(row["status"]) != "PENDING_REVIEW":
                raise StateConflictError("仅待审核活动可以撤回")
            self._transition(conn, event_id, int(row["version"]), "DRAFT", "PENDING_REVIEW", {
                "submitted_at": None,
            })
            audit_service.log(
                conn,
                user,
                "WITHDRAW_EVENT",
                "EVENT",
                object_id=event_id,
                before_status="PENDING_REVIEW",
                after_status="DRAFT",
                detail="撤回活动审核",
            )
        return self.get_visible(event_id, user)

    def approve(self, actor: CurrentUser | None, event_id: int) -> EventDetail:
        """管理员通过审核并发布。"""
        admin = require_role_of(actor, "ADMIN")
        with self._write() as conn:
            row = get_event(conn, event_id)
            if str(row["status"]) != "PENDING_REVIEW":
                raise StateConflictError("仅待审核活动可以通过")
            now_iso = as_iso()
            self._transition(conn, event_id, int(row["version"]), "PUBLISHED", "PENDING_REVIEW", {
                "approved_by": admin.id,
                "approved_at": now_iso,
                "reject_reason": None,
            })
            audit_service.log(
                conn,
                admin,
                "APPROVE_EVENT",
                "EVENT",
                object_id=event_id,
                before_status="PENDING_REVIEW",
                after_status="PUBLISHED",
                detail="审核通过并发布",
            )
            promoter = RegistrationService(conn)
            for session in event_repo.list_sessions(conn, event_id):
                for ticket_type in event_repo.list_ticket_types(conn, int(session["id"])):
                    promoter.promote_available_in_tx(conn, int(ticket_type["id"]), now_iso)
        return self.get_visible(event_id, admin)

    def reject(
        self,
        actor: CurrentUser | None,
        event_id: int,
        reason: str | None = None,
    ) -> EventDetail:
        """管理员驳回活动,理由必填(1–200 字)。"""
        admin = require_role_of(actor, "ADMIN")
        if not isinstance(reason, str) or not reason.strip():
            raise ValidationError("请填写驳回理由", {"field": "reason"})
        text = reason.strip()
        if len(text) > 200:
            raise ValidationError("驳回理由不能超过 200 个字符")
        with self._write() as conn:
            row = get_event(conn, event_id)
            if str(row["status"]) != "PENDING_REVIEW":
                raise StateConflictError("仅待审核活动可以驳回")
            self._transition(conn, event_id, int(row["version"]), "REJECTED", "PENDING_REVIEW", {
                "reject_reason": text,
            })
            audit_service.log(
                conn,
                admin,
                "REJECT_EVENT",
                "EVENT",
                object_id=event_id,
                before_status="PENDING_REVIEW",
                after_status="REJECTED",
                detail=f"驳回理由:{text}",
            )
        return self.get_visible(event_id, admin)

    def cancel(  # pylint: disable=too-many-locals
        self,
        actor: CurrentUser | None,
        event_id: int,
        reason: str | None = None,
    ) -> EventDetail:
        """取消已发布且未结束的活动:报名失效、票作废、候补取消、reserved 归零。"""
        user = require_role_of(actor, "ORGANIZER")
        reason = optional_text(reason, "取消原因")
        now = as_iso()
        with self._write() as conn:
            row = get_event(conn, event_id)
            require_self(user, int(row["organizer_id"]))
            status = str(row["status"])
            if status != "PUBLISHED":
                raise StateConflictError("仅已发布活动可以取消")
            sessions = event_repo.list_sessions(conn, event_id)
            if not sessions or str(sessions[-1]["end_time"]) <= now:
                raise StateConflictError("活动已结束,无法取消")
            released: dict[int, int] = {}
            cancelled = 0
            for item in reg_repo.list_for_event(conn, event_id):
                current = str(item["status"])
                if current in ("PENDING", "CONFIRMED"):
                    if not reg_repo.update_status(
                        conn,
                        int(item["id"]),
                        current,
                        "CANCELLED",
                        cancelled_at=now,
                        cancel_reason=reason or "活动取消",
                    ):
                        continue
                    cancelled += 1
                    type_id = int(item["ticket_type_id"])
                    released[type_id] = released.get(type_id, 0) + 1
                    ticket = ticket_repo.get_by_registration(conn, int(item["id"]))
                    if ticket is not None and str(ticket["status"]) == "VALID":
                        ticket_repo.update_status(conn, int(ticket["id"]), "VALID", "VOID")
            for type_id, count in released.items():
                if not event_repo.release_many(conn, type_id, count):
                    raise StateConflictError("余票计数异常,取消操作已回滚")
            waiting_cancelled = 0
            for session in sessions:
                for ticket_type in event_repo.list_ticket_types(conn, int(session["id"])):
                    head = waitlist_repo.head_waiting(conn, int(ticket_type["id"]))
                    while head is not None:
                        waitlist_repo.mark(conn, int(head["id"]), "CANCELLED", cancelled_at=now)
                        waiting_cancelled += 1
                        head = waitlist_repo.head_waiting(conn, int(ticket_type["id"]))
            self._transition(conn, event_id, int(row["version"]), "CANCELLED", "PUBLISHED", {
                "reject_reason": None,
            })
            detail = f"取消活动:{reason or '未填写理由'};取消报名 {cancelled} 条,取消候补 {waiting_cancelled} 条"
            audit_service.log(
                conn,
                user,
                "CANCEL_EVENT",
                "EVENT",
                object_id=event_id,
                before_status="PUBLISHED",
                after_status="CANCELLED",
                detail=detail,
            )
        return self.get_visible(event_id, user)

    def get_visible(self, event_id: int, actor: CurrentUser | None = None) -> EventDetail:
        """返回活动详情;未发布仅属主/管理员可见,否则 404。"""
        return QueryService(self._conn).detail(event_id, actor)

    def pending_reviews(self, actor: CurrentUser | None) -> list[EventDetail]:
        """管理员查看待审核活动列表。"""
        admin = require_role_of(actor, "ADMIN")
        conn = self._db()
        rows = event_repo.list_by_status(conn, "PENDING_REVIEW")
        query = QueryService(self._conn)
        return [query.detail(int(row["id"]), admin) for row in rows]

    # ---- 内部辅助 ----

    @staticmethod
    def _transition(  # pylint: disable=too-many-positional-arguments
        conn: sqlite3.Connection,
        event_id: int,
        version: int,
        new_status: str,
        expected_status: str,
        fields: Mapping[str, Any],
    ) -> None:
        """乐观锁迁移活动状态;版本冲突统一 409。"""
        payload = dict(fields)
        payload["status"] = new_status
        row = get_event(conn, event_id)
        if str(row["status"]) != expected_status:
            raise StateConflictError("活动状态已变化,请刷新后重试")
        try:
            event_repo.update(conn, event_id, version, payload)
        except StateConflictError as exc:
            raise ConflictError("活动已被他人修改,请刷新后重试", code="VERSION_CONFLICT") from exc

    def _apply_sessions(  # pylint: disable=too-many-locals
        self,
        conn: sqlite3.Connection,
        event_id: int,
        sessions: list[dict[str, Any]],
    ) -> bool:
        """按“完整期望集合”应用场次增删改,返回是否发生关键变更。"""
        existing = {int(row["id"]): row for row in event_repo.list_sessions(conn, event_id)}
        critical = False
        seen: set[int] = set()
        for index, item in enumerate(sessions, start=1):
            raw_id = item.get("id")
            if raw_id is None:
                body = {key: item[key] for key in ("name", *_SESSION_TIME_FIELDS)}
                created = event_repo.insert_session(conn, event_id, body)
                critical = True
                for ticket in item["ticket_types"]:
                    event_repo.insert_ticket_type(
                        conn,
                        int(created["id"]),
                        ticket["name"],
                        ticket["price_cents"],
                        ticket["quota"],
                    )
                continue
            if raw_id not in existing:
                raise ValidationError(f"第 {index} 个场次不存在或不属于该活动")
            seen.add(raw_id)
            old = existing[raw_id]
            changed = {
                key: item[key] for key in _SESSION_TIME_FIELDS if str(old[key]) != item[key]
            }
            if changed:
                critical = True
                event_repo.update_session(conn, raw_id, changed)
            if str(old["name"]) != item["name"]:
                event_repo.update_session(conn, raw_id, {"name": item["name"]})
            if self._apply_ticket_types(conn, raw_id, item["ticket_types"], index):
                critical = True
        for session_id in set(existing) - seen:
            if reg_repo.list_for_session(conn, session_id):
                raise StateConflictError("场次已有报名,不能删除")
            try:
                event_repo.delete_session(conn, session_id)
            except sqlite3.IntegrityError as exc:
                raise StateConflictError("场次存在候补记录,不能删除") from exc
            critical = True
        return critical

    @staticmethod
    def _apply_ticket_types(
        conn: sqlite3.Connection,
        session_id: int,
        ticket_types: list[dict[str, Any]],
        index: int,
    ) -> bool:
        """应用某场次的票种增删改,返回是否发生关键变更。"""
        existing = {
            int(row["id"]): row for row in event_repo.list_ticket_types(conn, session_id)
        }
        used = {int(row["ticket_type_id"]) for row in reg_repo.list_for_session(conn, session_id)}
        critical = False
        seen: set[int] = set()
        for ticket in ticket_types:
            raw_id = ticket.get("id")
            if raw_id is None:
                event_repo.insert_ticket_type(
                    conn, session_id, ticket["name"], ticket["price_cents"], ticket["quota"]
                )
                critical = True
                continue
            if raw_id not in existing:
                raise ValidationError(f"第 {index} 个场次包含不属于它的票种")
            seen.add(raw_id)
            old = existing[raw_id]
            updates: dict[str, Any] = {}
            if ticket["name"] != str(old["name"]):
                updates["name"] = ticket["name"]
            if ticket["price_cents"] != int(old["price_cents"]):
                updates["price_cents"] = ticket["price_cents"]
            if ticket["quota"] != int(old["quota"]):
                if raw_id in used:
                    occupied = reg_repo.count_occupied(conn, raw_id)
                    if ticket["quota"] < occupied:
                        raise StateConflictError(
                            f"票种「{ticket['name']}」已有 {occupied} 条有效报名,名额不能低于该数"
                        )
                updates["quota"] = ticket["quota"]
                critical = True
            if updates:
                event_repo.update_ticket_type(conn, raw_id, updates)
        for ticket_type_id in set(existing) - seen:
            if ticket_type_id in used:
                raise StateConflictError("票种已有报名,不能删除")
            try:
                event_repo.delete_ticket_type(conn, ticket_type_id)
            except sqlite3.IntegrityError as exc:
                raise StateConflictError("票种存在候补记录,不能删除") from exc
            critical = True
        return critical


__all__ = ["EventService"]
