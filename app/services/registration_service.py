"""报名服务:报价、HOLD 占位、确认出票、取消释放与候补递补。"""

from __future__ import annotations

import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from flask import current_app

from app import clock
from app.errors import (
    ConflictError,
    DeadlinePassedError,
    NotFoundError,
    SoldOutError,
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
    get_session,
    get_ticket_type,
    optional_text,
    require_actor,
    require_role_of,
    require_self,
    text_field,
)

DEFAULT_HOLD_SECONDS = 900


@dataclass(slots=True)
class Availability:
    """报价:活动/场次/票种 + 实时余量与可报名性。"""

    event_id: int
    event_title: str
    session_id: int
    session_name: str
    ticket_type_id: int
    ticket_type_name: str
    price_cents: int
    quota: int
    reserved: int
    signup_deadline: str
    can_register: bool
    reason: str

    @property
    def available(self) -> int:
        """余票 = quota − reserved。"""
        return max(self.quota - self.reserved, 0)

    def to_dict(self) -> dict[str, Any]:
        """返回可 JSON 序列化的报价。"""
        return {
            "event_id": self.event_id,
            "event_title": self.event_title,
            "session_id": self.session_id,
            "session_name": self.session_name,
            "ticket_type_id": self.ticket_type_id,
            "ticket_type_name": self.ticket_type_name,
            "price_cents": self.price_cents,
            "quota": self.quota,
            "reserved": self.reserved,
            "available": self.available,
            "signup_deadline": self.signup_deadline,
            "can_register": self.can_register,
            "reason": self.reason,
        }


def _holds(conn: sqlite3.Connection) -> int:
    """读取 HOLD_SECONDS 配置;无应用上下文时回退默认值。"""
    del conn
    try:
        value = current_app.config.get("HOLD_SECONDS", DEFAULT_HOLD_SECONDS)
    except RuntimeError:
        return DEFAULT_HOLD_SECONDS
    try:
        return int(value)
    except (TypeError, ValueError):
        return DEFAULT_HOLD_SECONDS


class RegistrationService(Service):
    """报名生命周期:创建(PENDING)→确认(CONFIRMED)/取消/过期。"""

    def __init__(
        self,
        conn: sqlite3.Connection | None = None,
        hold_seconds: int | None = None,
    ) -> None:
        super().__init__(conn)
        self._hold_seconds = hold_seconds

    def _hold(self) -> int:
        """返回本次预留的秒数。"""
        if self._hold_seconds is not None:
            return max(int(self._hold_seconds), 1)
        return max(_holds(self._db()), 1)

    def quote(
        self,
        actor: CurrentUser | None,
        session_id: int,
        ticket_type_id: int,
    ) -> Availability:
        """报价并给出当前是否可报名,不产生占位。"""
        del actor
        conn = self._db()
        session = get_session(conn, session_id)
        event = get_event(conn, int(session["event_id"]))
        ticket_type = get_ticket_type(conn, ticket_type_id)
        if int(ticket_type["session_id"]) != session_id:
            raise ValidationError("票种不属于该场次")
        available = max(int(ticket_type["quota"]) - int(ticket_type["reserved"]), 0)
        now = clock.iso_now()
        reason = ""
        if str(event["status"]) != "PUBLISHED":
            reason = "活动未发布或已取消"
        elif now > str(session["signup_deadline"]):
            reason = "报名已截止"
        elif available <= 0:
            reason = "该票种已售罄,可加入候补"
        return Availability(
            event_id=int(event["id"]),
            event_title=str(event["title"]),
            session_id=session_id,
            session_name=str(session["name"]),
            ticket_type_id=ticket_type_id,
            ticket_type_name=str(ticket_type["name"]),
            price_cents=int(ticket_type["price_cents"]),
            quota=int(ticket_type["quota"]),
            reserved=int(ticket_type["reserved"]),
            signup_deadline=str(session["signup_deadline"]),
            can_register=not reason,
            reason=reason,
        )

    def create(  # pylint: disable=too-many-locals
        self,
        actor: CurrentUser | None,
        session_id: int,
        ticket_type_id: int,
        idempotency_key: str,
        now: datetime | None = None,
    ) -> tuple[sqlite3.Row, bool]:
        """创建 PENDING 报名并原子占位;幂等键重复时返回原记录。"""
        user = require_role_of(actor, "PARTICIPANT")
        key = text_field(idempotency_key, "幂等键", 1, 128)
        now_iso = as_iso(now)
        expires_at = clock.to_iso(clock.parse_iso(now_iso) + timedelta(seconds=self._hold()))
        with self._write() as conn:
            existing = reg_repo.find_by_idempotency(conn, key)
            if existing is not None:
                if int(existing["user_id"]) != user.id:
                    raise ConflictError("幂等键已被其他用户使用", code="IDEMPOTENCY_CONFLICT")
                return existing, False
            session = get_session(conn, session_id)
            event = get_event(conn, int(session["event_id"]))
            if str(event["status"]) != "PUBLISHED":
                raise StateConflictError("活动未发布或已取消,无法报名")
            ticket_type = get_ticket_type(conn, ticket_type_id)
            if int(ticket_type["session_id"]) != session_id:
                raise ValidationError("票种不属于该场次")
            if now_iso > str(session["signup_deadline"]):
                raise DeadlinePassedError("报名已截止")
            if reg_repo.find_active(conn, user.id, session_id) is not None:
                raise ConflictError("您已报名该场次,请勿重复报名", code="DUPLICATE_REGISTRATION")
            if not event_repo.try_reserve(conn, ticket_type_id):
                raise SoldOutError("该票种已售罄")
            try:
                row = reg_repo.insert(
                    conn,
                    {
                        "user_id": user.id,
                        "event_id": int(event["id"]),
                        "session_id": session_id,
                        "ticket_type_id": ticket_type_id,
                        "status": "PENDING",
                        "idempotency_key": key,
                        "created_at": now_iso,
                        "expires_at": expires_at,
                    },
                )
            except sqlite3.IntegrityError as exc:
                # 唯一索引兜底失败时必须归还刚占用的名额,否则并发下会泄漏预留。
                event_repo.release(conn, ticket_type_id)
                replay = reg_repo.find_by_idempotency(conn, key)
                if replay is not None:
                    return replay, False
                raise ConflictError("您已报名该场次,请勿重复报名", code="DUPLICATE_REGISTRATION") from exc
            audit_service.log(
                conn,
                user,
                "CREATE_REGISTRATION",
                "REGISTRATION",
                object_id=int(row["id"]),
                after_status="PENDING",
                detail=(
                    f"{event['title']} / {session['name']} / "
                    f"{ticket_type['name']} 预留至 {expires_at}"
                ),
            )
            return row, True

    def confirm(
        self,
        actor: CurrentUser | None,
        registration_id: int,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """确认报名并出票;已确认时幂等返回当前状态。"""
        user = require_actor(actor)
        now_iso = as_iso(now)
        with self._write() as conn:
            row = reg_repo.get_for_update(conn, registration_id)
            if row is None:
                raise NotFoundError("报名不存在")
            require_self(user, int(row["user_id"]))
            status = str(row["status"])
            if status in ("CONFIRMED", "CHECKED_IN"):
                return {
                    "registration": row,
                    "ticket": ticket_repo.get_by_registration(conn, registration_id),
                    "already_confirmed": True,
                }
            if status != "PENDING":
                raise StateConflictError("当前报名状态不可确认")
            if row["expires_at"] is not None and str(row["expires_at"]) <= now_iso:
                raise ConflictError("预留已过期,请重新报名", code="EXPIRED")
            session = get_session(conn, int(row["session_id"]))
            if now_iso > str(session["signup_deadline"]):
                raise DeadlinePassedError("报名已截止,无法确认")
            event = get_event(conn, int(row["event_id"]))
            if str(event["status"]) != "PUBLISHED":
                raise StateConflictError("活动未发布或已取消,无法确认")
            if not reg_repo.update_status(
                conn,
                registration_id,
                "PENDING",
                "CONFIRMED",
                confirmed_at=now_iso,
            ):
                raise StateConflictError("报名状态已变化,请刷新后重试")
            ticket = self._issue_ticket(conn, row, now_iso)
            audit_service.log(
                conn,
                user,
                "CONFIRM_REGISTRATION",
                "REGISTRATION",
                object_id=registration_id,
                before_status="PENDING",
                after_status="CONFIRMED",
                detail=f"确认报名并出票:{ticket['ticket_no']}",
            )
            confirmed = reg_repo.get(conn, registration_id)
        return {"registration": confirmed, "ticket": ticket, "already_confirmed": False}

    def cancel(
        self,
        actor: CurrentUser | None,
        registration_id: int,
        reason: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """取消 PENDING/CONFIRMED 报名,释放名额并递补候补。"""
        user = require_actor(actor)
        reason = optional_text(reason, "取消原因")
        now_iso = as_iso(now)
        ticket_type_id = 0
        with self._write() as conn:
            row = reg_repo.get_for_update(conn, registration_id)
            if row is None:
                raise NotFoundError("报名不存在")
            require_self(user, int(row["user_id"]))
            status = str(row["status"])
            if status == "CANCELLED":
                return {
                    "registration": row,
                    "ticket": ticket_repo.get_by_registration(conn, registration_id),
                }
            if status not in ("PENDING", "CONFIRMED"):
                raise StateConflictError("已核验或已失效的报名不可取消")
            if not reg_repo.update_status(
                conn,
                registration_id,
                status,
                "CANCELLED",
                cancelled_at=now_iso,
                cancel_reason=reason,
            ):
                raise StateConflictError("报名状态已变化,请刷新后重试")
            ticket_type_id = int(row["ticket_type_id"])
            if not event_repo.release(conn, ticket_type_id):
                raise StateConflictError("余票计数异常,取消失败")
            ticket = ticket_repo.get_by_registration(conn, registration_id)
            if ticket is not None and str(ticket["status"]) == "VALID":
                ticket_repo.update_status(conn, int(ticket["id"]), "VALID", "VOID")
            audit_service.log(
                conn,
                user,
                "CANCEL_REGISTRATION",
                "REGISTRATION",
                object_id=registration_id,
                before_status=status,
                after_status="CANCELLED",
                detail=f"取消报名,释放票种 {ticket_type_id} 一个名额",
            )
            cancelled = reg_repo.get(conn, registration_id)
            promoted = self._promote_in_tx(conn, ticket_type_id, now_iso)
        return {
            "registration": cancelled,
            "ticket": ticket,
            "promoted_registration": promoted,
        }

    def mine(self, actor: CurrentUser | None) -> list[dict[str, Any]]:
        """返回当前用户的报名(含票、场次与活动展示字段)。"""
        user = require_actor(actor)
        conn = self._db()
        result: list[dict[str, Any]] = []
        for row in reg_repo.list_mine(conn, user.id):
            item = dict(row)
            ticket = ticket_repo.get_by_registration(conn, int(row["id"]))
            item["ticket"] = dict(ticket) if ticket is not None else None
            result.append(item)
        return result

    def expire_due(self, now: datetime | None = None) -> int:
        """批量过期到期的 PENDING 报名并释放/递补,返回处理条数。"""
        now_iso = as_iso(now)
        conn = self._db()
        candidates = reg_repo.list_expired_candidates(conn, now_iso, limit=200)
        handled = 0
        for candidate in candidates:
            registration_id = int(candidate["id"])
            ticket_type_id = int(candidate["ticket_type_id"])
            with self._write() as tx:
                row = reg_repo.get_for_update(tx, registration_id)
                if row is None or str(row["status"]) != "PENDING":
                    continue
                if row["expires_at"] is None or str(row["expires_at"]) > now_iso:
                    continue
                if not reg_repo.update_status(tx, registration_id, "PENDING", "EXPIRED"):
                    continue
                if not event_repo.release(tx, ticket_type_id):
                    raise StateConflictError("余票计数异常,过期处理已回滚")
                audit_service.log(
                    tx,
                    None,
                    "EXPIRE_REGISTRATION",
                    "REGISTRATION",
                    object_id=registration_id,
                    before_status="PENDING",
                    after_status="EXPIRED",
                    detail="预留超时,自动释放名额",
                )
                self._promote_in_tx(tx, ticket_type_id, now_iso)
                handled += 1
        return handled

    def promote_waitlist(
        self,
        ticket_type_id: int,
        now: datetime | None = None,
    ) -> sqlite3.Row | None:
        """为指定票种递补队首候补;无空位/已截止/已满时返回 None。"""
        with self._write() as conn:
            return self._promote_in_tx(conn, ticket_type_id, as_iso(now))

    def promote_available_in_tx(
        self,
        conn: sqlite3.Connection,
        ticket_type_id: int,
        now_iso: str,
    ) -> list[sqlite3.Row]:
        """在调用方的写事务内按顺序递补,直到该票种没有余量或队列为空。"""
        promoted: list[sqlite3.Row] = []
        while (row := self._promote_in_tx(conn, ticket_type_id, now_iso)) is not None:
            promoted.append(row)
        return promoted

    # ---- 内部辅助 ----

    @staticmethod
    def _issue_ticket(
        conn: sqlite3.Connection,
        row: sqlite3.Row,
        now_iso: str,
    ) -> sqlite3.Row:
        """为已确认报名生成唯一票号与二维码令牌。"""
        event_id = int(row["event_id"])
        registration_id = int(row["id"])
        ticket_no = f"EVT-{event_id}-{registration_id:06d}"
        if ticket_repo.exists_no(conn, ticket_no):
            raise StateConflictError("票号已存在,报名数据异常")
        for _ in range(5):
            token = secrets.token_urlsafe(24)
            if ticket_repo.exists_qr_token(conn, token):
                continue
            return ticket_repo.insert(
                conn,
                {
                    "registration_id": registration_id,
                    "ticket_no": ticket_no,
                    "qr_token": token,
                    "status": "VALID",
                    "issued_at": now_iso,
                },
            )
        raise StateConflictError("二维码令牌生成失败,请重试")

    def _promote_in_tx(
        self,
        conn: sqlite3.Connection,
        ticket_type_id: int,
        now_iso: str,
    ) -> sqlite3.Row | None:
        """在同一事务内把队首候补转为 PENDING 报名。"""
        while True:
            entry = waitlist_repo.head_waiting(conn, ticket_type_id)
            if entry is None:
                return None
            entry_id = int(entry["id"])
            session = get_session(conn, int(entry["session_id"]))
            event = get_event(conn, int(entry["event_id"]))
            ticket_type = get_ticket_type(conn, ticket_type_id)
            if str(event["status"]) != "PUBLISHED" or now_iso > str(session["signup_deadline"]):
                return None
            if int(ticket_type["reserved"]) >= int(ticket_type["quota"]):
                return None
            user_id = int(entry["user_id"])
            if reg_repo.find_active(conn, user_id, int(entry["session_id"])) is not None:
                waitlist_repo.mark(conn, entry_id, "CANCELLED", cancelled_at=now_iso)
                audit_service.log(
                    conn,
                    None,
                    "CANCEL_WAITLIST",
                    "WAITLIST",
                    object_id=entry_id,
                    before_status="WAITING",
                    after_status="CANCELLED",
                    detail="用户已有有效报名,候补自动取消",
                )
                continue
            if not event_repo.try_reserve(conn, ticket_type_id):
                return None
            expires_at = clock.to_iso(
                clock.parse_iso(now_iso) + timedelta(seconds=self._hold())
            )
            registration = reg_repo.insert(
                conn,
                {
                    "user_id": user_id,
                    "event_id": int(event["id"]),
                    "session_id": int(session["id"]),
                    "ticket_type_id": ticket_type_id,
                    "status": "PENDING",
                    "idempotency_key": f"waitlist-{entry_id}",
                    "created_at": now_iso,
                    "expires_at": expires_at,
                },
            )
            if not waitlist_repo.mark(
                conn,
                entry_id,
                "PROMOTED",
                promoted_registration_id=int(registration["id"]),
            ):
                raise StateConflictError("候补状态已变化,递补失败")
            audit_service.log(
                conn,
                None,
                "PROMOTE_WAITLIST",
                "WAITLIST",
                object_id=entry_id,
                before_status="WAITING",
                after_status="PROMOTED",
                detail=f"递补生成报名 {registration['id']},预留至 {expires_at}",
            )
            return registration


__all__ = ["DEFAULT_HOLD_SECONDS", "Availability", "RegistrationService"]
