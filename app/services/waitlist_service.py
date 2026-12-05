"""候补服务:满员后排队、取消与我的候补。"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

from app.errors import (
    ConflictError,
    DeadlinePassedError,
    NotFoundError,
    StateConflictError,
    ValidationError,
)
from app.models import CurrentUser
from app.repositories import registrations as reg_repo
from app.repositories import waitlist as waitlist_repo
from app.services import audit_service
from app.services.common import (
    Service,
    as_iso,
    get_event,
    get_session,
    get_ticket_type,
    require_role_of,
    require_self,
)


class WaitlistService(Service):
    """候补队列:仅无余票时可加入,递补由报名服务负责。"""

    def join(
        self,
        actor: CurrentUser | None,
        session_id: int,
        ticket_type_id: int,
        now: datetime | None = None,
    ) -> sqlite3.Row:
        """加入候补;已在候补则返回原记录。"""
        user = require_role_of(actor, "PARTICIPANT")
        now_iso = as_iso(now)
        with self._write() as conn:
            existing = waitlist_repo.find_waiting(conn, user.id, ticket_type_id)
            if existing is not None:
                return existing
            session = get_session(conn, session_id)
            event = get_event(conn, int(session["event_id"]))
            ticket_type = get_ticket_type(conn, ticket_type_id)
            if int(ticket_type["session_id"]) != session_id:
                raise ValidationError("票种不属于该场次")
            if str(event["status"]) != "PUBLISHED":
                raise StateConflictError("活动未发布或已取消,无法加入候补")
            if now_iso > str(session["signup_deadline"]):
                raise DeadlinePassedError("报名已截止,无法加入候补")
            if reg_repo.find_active(conn, user.id, session_id) is not None:
                raise ConflictError("您已有该场次有效报名,无需候补", code="DUPLICATE_REGISTRATION")
            if int(ticket_type["reserved"]) < int(ticket_type["quota"]):
                raise ConflictError("该票种仍有余票,请直接报名", code="TICKETS_AVAILABLE")
            try:
                row = waitlist_repo.insert(
                    conn,
                    {
                        "user_id": user.id,
                        "event_id": int(event["id"]),
                        "session_id": session_id,
                        "ticket_type_id": ticket_type_id,
                        "status": "WAITING",
                        "joined_at": now_iso,
                    },
                )
            except sqlite3.IntegrityError as exc:
                replay = waitlist_repo.find_waiting(conn, user.id, ticket_type_id)
                if replay is not None:
                    return replay
                raise ConflictError("您已在该票种候补中", code="DUPLICATE_WAITLIST") from exc
            audit_service.log(
                conn,
                user,
                "JOIN_WAITLIST",
                "WAITLIST",
                object_id=int(row["id"]),
                after_status="WAITING",
                detail=f"{event['title']} / {session['name']} / {ticket_type['name']} 加入候补",
            )
            return row

    def cancel(
        self,
        actor: CurrentUser | None,
        waitlist_id: int,
        now: datetime | None = None,
    ) -> None:
        """取消自己的候补;已取消时幂等返回。"""
        user = require_role_of(actor, "PARTICIPANT")
        now_iso = as_iso(now)
        with self._write() as conn:
            row = waitlist_repo.get(conn, waitlist_id)
            if row is None:
                raise NotFoundError("候补记录不存在")
            require_self(user, int(row["user_id"]))
            status = str(row["status"])
            if status == "CANCELLED":
                return
            if status != "WAITING":
                raise StateConflictError("该候补已递补或已失效,不可取消")
            if not waitlist_repo.mark(conn, waitlist_id, "CANCELLED", cancelled_at=now_iso):
                raise StateConflictError("候补状态已变化,请刷新后重试")
            audit_service.log(
                conn,
                user,
                "CANCEL_WAITLIST",
                "WAITLIST",
                object_id=waitlist_id,
                before_status="WAITING",
                after_status="CANCELLED",
                detail="用户主动取消候补",
            )

    def mine(self, actor: CurrentUser | None) -> list[dict[str, Any]]:
        """返回当前用户的候补记录。"""
        user = require_role_of(actor, "PARTICIPANT")
        conn = self._db()
        return [dict(row) for row in waitlist_repo.list_mine(conn, user.id)]


__all__ = ["WaitlistService"]
