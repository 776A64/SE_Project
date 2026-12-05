"""领域模型行映射的测试。"""

from __future__ import annotations

import sqlite3
from typing import Any

from app.models import (
    Checkin,
    CheckinAssignment,
    CurrentUser,
    Event,
    EventSession,
    OperationLog,
    Registration,
    Role,
    Ticket,
    TicketType,
    User,
    WaitlistEntry,
)


def _row(mapping: dict[str, Any]) -> sqlite3.Row:
    """把字典转成 sqlite3.Row,模拟真实查询结果。"""
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        keys = ", ".join(f'"{key}"' for key in mapping)
        placeholders = ", ".join("?" for _ in mapping)
        connection.execute(f"CREATE TABLE t ({keys})")
        connection.execute(f"INSERT INTO t ({keys}) VALUES ({placeholders})", tuple(mapping.values()))
        row = connection.execute("SELECT * FROM t").fetchone()
        assert row is not None
        return row
    finally:
        connection.close()


def test_user_and_role_from_row() -> None:
    """用户与角色字段应完整映射。"""
    user = User.from_row(
        _row(
            {
                "id": 7,
                "username": "alice",
                "password_hash": "hash",
                "display_name": "爱丽丝",
                "phone": "13800000000",
                "created_at": "2026-01-01T00:00:00Z",
            }
        )
    )
    assert (user.id, user.username, user.display_name, user.phone) == (
        7,
        "alice",
        "爱丽丝",
        "13800000000",
    )
    role = Role.from_row(_row({"id": 1, "code": "ADMIN", "name": "平台管理员"}))
    assert (role.code, role.name) == ("ADMIN", "平台管理员")


def test_event_and_session_from_row() -> None:
    """活动与场次的全部字段应映射,包含版本号。"""
    event = Event.from_row(
        _row(
            {
                "id": 1,
                "organizer_id": 2,
                "title": "音乐会",
                "type": "音乐",
                "city": "上海",
                "venue": "音乐厅",
                "description": "描述",
                "cover_color": "#1d4ed8",
                "promo_paid": 1,
                "status": "PUBLISHED",
                "reject_reason": None,
                "submitted_at": "2026-01-01T00:00:00Z",
                "approved_by": 3,
                "approved_at": "2026-01-02T00:00:00Z",
                "created_at": "2026-01-01T00:00:00Z",
                "updated_at": "2026-01-02T00:00:00Z",
                "version": 4,
            }
        )
    )
    assert (event.id, event.status, event.version, event.promo_paid) == (1, "PUBLISHED", 4, 1)
    session = EventSession.from_row(
        _row(
            {
                "id": 5,
                "event_id": 1,
                "name": "晚场",
                "start_time": "2026-05-01T11:00:00Z",
                "end_time": "2026-05-01T13:00:00Z",
                "checkin_start": "2026-05-01T10:00:00Z",
                "checkin_end": "2026-05-01T12:00:00Z",
                "signup_deadline": "2026-04-30T00:00:00Z",
            }
        )
    )
    assert (session.id, session.event_id, session.name) == (5, 1, "晚场")


def test_ticket_type_available() -> None:
    """剩余名额等于名额减已预留。"""
    ticket_type = TicketType.from_row(
        _row(
            {
                "id": 3,
                "session_id": 5,
                "name": "普通票",
                "price_cents": 12800,
                "quota": 50,
                "reserved": 12,
            }
        )
    )
    assert ticket_type.available == 38
    assert ticket_type.price_cents == 12800
    full = TicketType(id=4, session_id=5, name="售罄票", price_cents=0, quota=2, reserved=2)
    assert full.available == 0


def test_registration_and_ticket_from_row() -> None:
    """报名与票券字段应映射,包括可空时间。"""
    registration = Registration.from_row(
        _row(
            {
                "id": 11,
                "user_id": 7,
                "event_id": 1,
                "session_id": 5,
                "ticket_type_id": 3,
                "status": "PENDING",
                "idempotency_key": "key-1",
                "created_at": "2026-01-01T00:00:00Z",
                "expires_at": "2026-01-01T00:15:00Z",
                "confirmed_at": None,
                "cancelled_at": None,
                "cancel_reason": None,
                "version": 0,
            }
        )
    )
    assert (registration.status, registration.expires_at, registration.version) == (
        "PENDING",
        "2026-01-01T00:15:00Z",
        0,
    )
    ticket = Ticket.from_row(
        _row(
            {
                "id": 12,
                "registration_id": 11,
                "ticket_no": "T202601010001",
                "qr_token": "token",
                "status": "VALID",
                "issued_at": "2026-01-01T00:01:00Z",
            }
        )
    )
    assert (ticket.ticket_no, ticket.status) == ("T202601010001", "VALID")


def test_waitlist_checkin_and_log_from_row() -> None:
    """候补、核验与日志字段应映射。"""
    entry = WaitlistEntry.from_row(
        _row(
            {
                "id": 1,
                "user_id": 7,
                "event_id": 1,
                "session_id": 5,
                "ticket_type_id": 3,
                "status": "WAITING",
                "joined_at": "2026-01-01T00:00:00Z",
                "promoted_registration_id": None,
                "cancelled_at": None,
            }
        )
    )
    assert (entry.status, entry.promoted_registration_id) == ("WAITING", None)
    checkin = Checkin.from_row(
        _row(
            {
                "id": 2,
                "ticket_id": 12,
                "registration_id": 11,
                "operator_id": 9,
                "session_id": 5,
                "checked_at": "2026-05-01T11:05:00Z",
                "result": "OK",
                "note": "正常入场",
            }
        )
    )
    assert (checkin.result, checkin.note) == ("OK", "正常入场")
    log = OperationLog.from_row(
        _row(
            {
                "id": 3,
                "actor_id": 9,
                "actor_role": "ADMIN",
                "object_type": "EVENT",
                "object_id": 1,
                "action": "APPROVE",
                "before_status": "PENDING_REVIEW",
                "after_status": "PUBLISHED",
                "result": "SUCCESS",
                "detail": "审核通过",
                "request_id": "req-1",
                "ip": "127.0.0.1",
                "created_at": "2026-01-01T00:00:00Z",
            }
        )
    )
    assert (log.action, log.before_status, log.after_status) == (
        "APPROVE",
        "PENDING_REVIEW",
        "PUBLISHED",
    )


def test_checkin_assignment_from_row() -> None:
    """授权关系应映射用户与场次。"""
    assignment = CheckinAssignment.from_row(_row({"user_id": 9, "session_id": 5}))
    assert (assignment.user_id, assignment.session_id) == (9, 5)


def test_current_user_roles() -> None:
    """has_role 与 role_label 应按角色判断与取最高优先级。"""
    guest = CurrentUser(id=1, display_name="访客")
    assert guest.has_role("PARTICIPANT") is False
    assert guest.role_label == "访客"
    user = CurrentUser(
        id=2,
        display_name="小明",
        roles=["PARTICIPANT", "INSPECTOR"],
    )
    assert user.has_role("INSPECTOR") is True
    assert user.has_role("ADMIN") is False
    assert user.role_label == "检票人员"
    admin = CurrentUser(id=3, display_name="管理员", roles=["ADMIN", "ORGANIZER"])
    assert admin.role_label == "平台管理员"


def test_current_user_from_row_and_user() -> None:
    """支持逗号分隔角色列与既有用户实体。"""
    current = CurrentUser.from_row(
        _row({"id": 7, "display_name": "爱丽丝", "roles": "PARTICIPANT,ORGANIZER"})
    )
    assert current.roles == ["PARTICIPANT", "ORGANIZER"]
    assert current.has_role("ORGANIZER") is True
    plain = CurrentUser.from_row(_row({"id": 8, "display_name": "无角色"}))
    assert plain.roles == []
    from_user = CurrentUser.from_user(
        User(
            id=9,
            username="bob",
            password_hash="hash",
            display_name="鲍勃",
            phone=None,
            created_at="2026-01-01T00:00:00Z",
        ),
        ["PARTICIPANT"],
    )
    assert (from_user.id, from_user.display_name, from_user.roles) == (
        9,
        "鲍勃",
        ["PARTICIPANT"],
    )
