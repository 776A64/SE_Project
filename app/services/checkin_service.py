"""检票服务:票号查询、只读评估、核验、爽约标记与最近记录。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.errors import ForbiddenError, StateConflictError
from app.models import CurrentUser
from app.repositories import checkin_assignments as assignment_repo
from app.repositories import checkins as checkin_repo
from app.repositories import events as event_repo
from app.repositories import registrations as reg_repo
from app.repositories import tickets as ticket_repo
from app.services import audit_service
from app.services.common import Service, as_iso, get_event, get_session, require_actor

RESULT_MESSAGES = {
    "OK": "票号有效,可以核验",
    "NOT_FOUND": "票号不存在",
    "NOT_CONFIRMED": "报名未确认或已失效",
    "WRONG_SESSION": "票不属于当前场次",
    "OUT_OF_WINDOW": "当前不在检票时间窗内",
    "NOT_AUTHORIZED": "您未被分配到该场次,无检票权限",
    "EVENT_CANCELLED": "活动已取消,无法检票",
    "ALREADY_CHECKED_IN": "该票已核验,请勿重复检票",
}


def _result(code: str, message: str, **extra: Any) -> dict[str, Any]:
    """构造检票结果(业务失败也返回 result)。"""
    payload: dict[str, Any] = {"result": code, "message": message}
    payload.update(extra)
    return payload


def _evaluate(  # pylint: disable=too-many-return-statements
    conn: Any,
    operator_id: int,
    ticket_no: str,
    session_id: int | None,
    now_iso: str,
) -> tuple[str, dict[str, Any]]:
    """只读评估票能否核验,返回 (result, 票/报名/场次/活动载荷)。"""
    ticket = ticket_repo.get_by_no(conn, ticket_no)
    if ticket is None:
        return "NOT_FOUND", {}
    registration = reg_repo.get(conn, int(ticket["registration_id"]))
    if registration is None:
        return "NOT_FOUND", {}
    session = get_session(conn, int(registration["session_id"]))
    event = get_event(conn, int(registration["event_id"]))
    # 先判授权再组装载荷:未分配的检票员不应看到他人报名与活动详情。
    if not assignment_repo.is_assigned(conn, operator_id, int(session["id"])):
        return "NOT_AUTHORIZED", {}
    payload: dict[str, Any] = {
        "ticket": dict(ticket),
        "registration": dict(registration),
        "session": dict(session),
        "event": dict(event),
    }
    if str(event["status"]) == "CANCELLED":
        return "EVENT_CANCELLED", payload
    if session_id is not None and int(session_id) != int(session["id"]):
        return "WRONG_SESSION", payload
    existing = checkin_repo.get_by_ticket(conn, int(ticket["id"]))
    if existing is not None or str(ticket["status"]) == "USED":
        payload["checked_at"] = None if existing is None else str(existing["checked_at"])
        return "ALREADY_CHECKED_IN", payload
    if str(registration["status"]) != "CONFIRMED":
        return "NOT_CONFIRMED", payload
    if now_iso < str(session["checkin_start"]) or now_iso > str(session["checkin_end"]):
        return "OUT_OF_WINDOW", payload
    return "OK", payload


class CheckinService(Service):
    """现场检票:授权、时间窗、幂等核验与爽约。"""

    def lookup(
        self,
        actor: CurrentUser | None,
        ticket_no: str,
        session_id: int | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """只读评估票状态,返回 result + 票/报名/场次/活动,不改变数据。"""
        operator = require_actor(actor)
        conn = self._db()
        result, payload = _evaluate(
            conn, operator.id, ticket_no, session_id, as_iso(now)
        )
        return _result(result, RESULT_MESSAGES[result], **payload)

    def verify(  # pylint: disable=too-many-locals
        self,
        actor: CurrentUser | None,
        ticket_no: str,
        session_id: int | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """核验票;业务失败以 result 返回,未授权固定抛 403。"""
        operator = require_actor(actor)
        now_iso = as_iso(now)
        conn = self._db()
        result, payload = _evaluate(conn, operator.id, ticket_no, session_id, now_iso)
        if result == "NOT_AUTHORIZED":
            raise ForbiddenError(RESULT_MESSAGES[result])
        if result != "OK":
            return _result(result, RESULT_MESSAGES[result], **payload)

        with self._write() as tx:
            fresh, fresh_payload = _evaluate(
                tx, operator.id, ticket_no, session_id, now_iso
            )
            if fresh == "NOT_AUTHORIZED":
                raise ForbiddenError(RESULT_MESSAGES[fresh])
            if fresh != "OK":
                return _result(fresh, RESULT_MESSAGES[fresh], **fresh_payload)
            registration = reg_repo.get_for_update(
                tx, int(fresh_payload["registration"]["id"])
            )
            ticket = ticket_repo.get(tx, int(fresh_payload["ticket"]["id"]))
            if registration is None or ticket is None:
                return _result("NOT_FOUND", RESULT_MESSAGES["NOT_FOUND"])
            if not reg_repo.update_status(
                tx, int(registration["id"]), "CONFIRMED", "CHECKED_IN"
            ):
                return _result("NOT_CONFIRMED", "报名状态已变化,无法核验")
            if not ticket_repo.update_status(tx, int(ticket["id"]), "VALID", "USED"):
                raise StateConflictError("票状态已变化,核验失败")
            record = checkin_repo.insert(
                tx,
                {
                    "ticket_id": int(ticket["id"]),
                    "registration_id": int(registration["id"]),
                    "operator_id": operator.id,
                    "session_id": int(registration["session_id"]),
                    "checked_at": now_iso,
                    "result": "OK",
                    "note": "",
                },
            )
            audit_service.log(
                tx,
                operator,
                "CHECKIN",
                "TICKET",
                object_id=int(ticket["id"]),
                before_status="VALID",
                after_status="USED",
                detail=f"核验票 {ticket_no} / 场次 {registration['session_id']}",
            )
            payload = {
                "checkin": dict(record),
                "ticket": dict(ticket_repo.get(tx, int(ticket["id"]))),
                "registration": dict(reg_repo.get(tx, int(registration["id"]))),
            }
        return _result("OK", RESULT_MESSAGES["OK"], **payload)

    def mark_no_show(self, now: datetime | None = None) -> int:
        """把已过检票窗仍未核验的 CONFIRMED 报名标记为 NO_SHOW,返回条数。"""
        now_iso = as_iso(now)
        conn = self._db()
        session_ids: list[int] = []
        for status in ("PUBLISHED", "FINISHED"):
            for event in event_repo.list_by_status(conn, status):
                for session in event_repo.list_sessions(conn, int(event["id"])):
                    if str(session["checkin_end"]) < now_iso:
                        session_ids.append(int(session["id"]))
        handled = 0
        for session_id in session_ids:
            for candidate in reg_repo.list_for_session(conn, session_id, status="CONFIRMED"):
                registration_id = int(candidate["id"])
                with self._write() as tx:
                    if reg_repo.update_status(tx, registration_id, "CONFIRMED", "NO_SHOW"):
                        audit_service.log(
                            tx,
                            None,
                            "MARK_NO_SHOW",
                            "REGISTRATION",
                            object_id=registration_id,
                            before_status="CONFIRMED",
                            after_status="NO_SHOW",
                            detail="检票窗结束仍未核验,标记爽约(不释放名额)",
                        )
                        handled += 1
        return handled

    def recent(self, actor: CurrentUser | None, limit: int = 20) -> list[dict[str, Any]]:
        """返回当前检票员被授权场次的最近核验记录。"""
        operator = require_actor(actor)
        conn = self._db()
        session_ids = assignment_repo.list_session_ids(conn, operator.id)
        if not session_ids:
            return []
        bounded = max(1, min(int(limit), 100))
        return [dict(row) for row in checkin_repo.list_recent(conn, session_ids, bounded)]


__all__ = ["RESULT_MESSAGES", "CheckinService"]
