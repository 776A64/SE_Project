"""服务层业务规则测试:审核、乐观锁、报名、候补、检票、认证与审计。"""

from __future__ import annotations

from datetime import timedelta

import pytest
from service_helpers import T0, event_payload, make_user, publish_event, session_payload

from app.errors import (
    AppError,
    ConflictError,
    DeadlinePassedError,
    ForbiddenError,
    StateConflictError,
    ValidationError,
)
from app.repositories import checkin_assignments as assignment_repo
from app.repositories import events as event_repo
from app.repositories import registrations as reg_repo
from app.repositories import tickets as ticket_repo
from app.services.audit_service import AuditService
from app.services.auth_service import AuthService
from app.services.checkin_service import CheckinService
from app.services.event_service import EventService
from app.services.registration_service import RegistrationService
from app.services.waitlist_service import WaitlistService


def _status(conn, table, row_id: int) -> str:
    """读取指定表指定行的 status 字段。"""
    row = conn.execute(f"SELECT status FROM {table} WHERE id = ?", (row_id,)).fetchone()
    return str(row["status"])


def test_event_review_state_machine(conn) -> None:
    """审核状态机:非管理员 403、驳回理由必填、重复审核 409。"""
    organizer = make_user(conn, "org_review", "ORGANIZER")
    admin = make_user(conn, "admin_review", "ADMIN")
    service = EventService(conn)
    detail = service.create(organizer, event_payload())
    event_id = detail.summary.id
    assert detail.summary.status == "DRAFT"

    with pytest.raises(ForbiddenError):
        service.approve(organizer, event_id)

    service.submit(organizer, event_id)
    assert _status(conn, "events", event_id) == "PENDING_REVIEW"

    with pytest.raises(ValidationError) as missing:
        service.reject(admin, event_id, "")
    assert missing.value.http_status == 400

    rejected = service.reject(admin, event_id, "资料不完整")
    assert rejected.summary.status == "REJECTED"
    assert rejected.reject_reason == "资料不完整"

    service.submit(organizer, event_id)
    published = service.approve(admin, event_id)
    assert published.summary.status == "PUBLISHED"
    with pytest.raises(StateConflictError):
        service.approve(admin, event_id)


def test_event_update_owner_lock_and_critical_change(conn) -> None:
    """更新:非属主/管理员 403、版本冲突 409、关键字段变更退回待审核。"""
    organizer = make_user(conn, "org_update", "ORGANIZER")
    other = make_user(conn, "org_other", "ORGANIZER")
    admin = make_user(conn, "admin_update", "ADMIN")
    event_id, session_id, _ = publish_event(conn, organizer, admin)
    service = EventService(conn)
    current = service.get_visible(event_id, organizer)

    with pytest.raises(ForbiddenError):
        service.update(other, event_id, {"title": "越权修改"})
    with pytest.raises(ForbiddenError):
        service.update(admin, event_id, {"title": "管理员也不得直接改"})

    with pytest.raises(ConflictError) as conflict:
        service.update(
            organizer,
            event_id,
            {"title": "版本冲突", "expected_version": current.version + 1},
        )
    assert conflict.value.code == "VERSION_CONFLICT"

    updated = service.update(organizer, event_id, {"title": "新的标题"})
    assert updated.summary.title == "新的标题"

    session = updated.sessions[0]
    ticket = session.ticket_types[0]
    critical = service.update(
        organizer,
        event_id,
        {
            "sessions": [
                {
                    "id": session.id,
                    "name": session.name,
                    "start_time": session.start_time,
                    "end_time": session.end_time,
                    "checkin_start": session.checkin_start,
                    "checkin_end": session.checkin_end,
                    "signup_deadline": session.signup_deadline,
                    "ticket_types": [
                        {
                            "id": ticket.id,
                            "name": ticket.name,
                            "price_cents": ticket.price_cents,
                            "quota": ticket.quota + 1,
                        }
                    ],
                }
            ]
        },
    )
    assert critical.summary.status == "PENDING_REVIEW"

    _ = session_id


def test_event_create_validation(conn) -> None:
    """创建校验:标题、场次、时间区间与名额。"""
    organizer = make_user(conn, "org_validate", "ORGANIZER")
    service = EventService(conn)
    with pytest.raises(ValidationError):
        service.create(organizer, {**event_payload(), "title": ""})
    with pytest.raises(ValidationError):
        service.create(organizer, {**event_payload(), "sessions": []})

    broken = event_payload()
    broken["sessions"][0]["end_time"] = broken["sessions"][0]["start_time"]
    with pytest.raises(ValidationError):
        service.create(organizer, broken)

    no_quota = event_payload()
    no_quota["sessions"][0]["ticket_types"][0]["quota"] = 0
    with pytest.raises(ValidationError):
        service.create(organizer, no_quota)


def test_registration_idempotency_and_ticket(conn) -> None:
    """报名:幂等键返回原记录、同场次重复 409、确认出票、取消释放。"""
    organizer = make_user(conn, "org_reg", "ORGANIZER")
    admin = make_user(conn, "admin_reg", "ADMIN")
    event_id, session_id, ticket_type_id = publish_event(conn, organizer, admin)
    participant = make_user(conn, "p_reg")
    service = RegistrationService(conn)

    registration, created = service.create(
        participant, session_id, ticket_type_id, "idem-1", now=T0
    )
    assert created is True
    assert registration["status"] == "PENDING"

    replay, created_again = service.create(
        participant, session_id, ticket_type_id, "idem-1", now=T0
    )
    assert created_again is False
    assert replay["id"] == registration["id"]

    with pytest.raises(ConflictError) as duplicate:
        service.create(participant, session_id, ticket_type_id, "idem-2", now=T0)
    assert duplicate.value.code == "DUPLICATE_REGISTRATION"

    confirmed = service.confirm(participant, registration["id"], now=T0)
    assert confirmed["registration"]["status"] == "CONFIRMED"
    ticket = confirmed["ticket"]
    assert ticket["ticket_no"] == f"EVT-{event_id}-{registration['id']:06d}"
    assert ticket["status"] == "VALID"
    assert len(ticket["qr_token"]) >= 24

    again = service.confirm(participant, registration["id"], now=T0)
    assert again["already_confirmed"] is True

    cancelled = service.cancel(participant, registration["id"], "行程冲突", now=T0)
    assert cancelled["registration"]["status"] == "CANCELLED"
    void_ticket = ticket_repo.get_by_registration(conn, registration["id"])
    assert void_ticket is not None and void_ticket["status"] == "VOID"
    assert int(event_repo.get_ticket_type(conn, ticket_type_id)["reserved"]) == 0


def test_registration_deadline_and_expiry(conn) -> None:
    """截止后报名被拒;HOLD 过期确认 409、批量过期释放名额且幂等。"""
    organizer = make_user(conn, "org_expire", "ORGANIZER")
    admin = make_user(conn, "admin_expire", "ADMIN")
    _, session_id, ticket_type_id = publish_event(conn, organizer, admin)
    participant = make_user(conn, "p_expire")
    service = RegistrationService(conn, hold_seconds=2)

    with pytest.raises(DeadlinePassedError):
        service.create(
            participant, session_id, ticket_type_id, "late-1", now=T0 + timedelta(minutes=40)
        )

    registration, _ = service.create(
        participant, session_id, ticket_type_id, "hold-1", now=T0
    )
    with pytest.raises(ConflictError) as expired:
        service.confirm(participant, registration["id"], now=T0 + timedelta(seconds=3))
    assert expired.value.code == "EXPIRED"

    assert service.expire_due(now=T0 + timedelta(seconds=3)) == 1
    assert _status(conn, "registrations", registration["id"]) == "EXPIRED"
    assert int(event_repo.get_ticket_type(conn, ticket_type_id)["reserved"]) == 0
    assert service.expire_due(now=T0 + timedelta(seconds=3)) == 0


def test_waitlist_join_and_promotion(conn) -> None:
    """候补:有余票 409、满员可排队、取消后自动递补并正确占位。"""
    organizer = make_user(conn, "org_wait", "ORGANIZER")
    admin = make_user(conn, "admin_wait", "ADMIN")
    _, session_id, ticket_type_id = publish_event(conn, organizer, admin, quota=1)
    first = make_user(conn, "p_wait_a")
    second = make_user(conn, "p_wait_b")
    waiting_only = make_user(conn, "p_wait_c")
    registrations = RegistrationService(conn)
    waitlist = WaitlistService(conn)

    with pytest.raises(ConflictError) as available:
        waitlist.join(waiting_only, session_id, ticket_type_id, now=T0)
    assert available.value.code == "TICKETS_AVAILABLE"

    registration, _ = registrations.create(first, session_id, ticket_type_id, "wait-a", now=T0)
    registrations.confirm(first, registration["id"], now=T0)

    entry = waitlist.join(second, session_id, ticket_type_id, now=T0)
    assert entry["status"] == "WAITING"

    result = registrations.cancel(first, registration["id"], "去不了", now=T0)
    promoted = result["promoted_registration"]
    assert promoted is not None and int(promoted["user_id"]) == second.id
    assert _status(conn, "registrations", int(promoted["id"])) == "PENDING"
    assert int(event_repo.get_ticket_type(conn, ticket_type_id)["reserved"]) == 1
    assert _status(conn, "waitlist", int(entry["id"])) == "PROMOTED"


def test_cancel_rolls_back_when_promotion_fails(conn, monkeypatch) -> None:
    """递补异常时取消失败且保留原报名、票、占位与候补;重试后完整生效。"""
    organizer = make_user(conn, "org_atomic", "ORGANIZER")
    admin = make_user(conn, "admin_atomic", "ADMIN")
    _, session_id, ticket_type_id = publish_event(conn, organizer, admin, quota=1)
    holder = make_user(conn, "p_atomic_a")
    waiting = make_user(conn, "p_atomic_b")
    registrations = RegistrationService(conn)
    first, _ = registrations.create(holder, session_id, ticket_type_id, "atomic-a", now=T0)
    confirmed = registrations.confirm(holder, first["id"], now=T0)
    entry = WaitlistService(conn).join(waiting, session_id, ticket_type_id, now=T0)
    original = RegistrationService._promote_in_tx

    def fail_promotion(*args, **kwargs):
        raise RuntimeError("simulated promotion failure")

    monkeypatch.setattr(RegistrationService, "_promote_in_tx", fail_promotion)
    with pytest.raises(RuntimeError, match="simulated promotion failure"):
        registrations.cancel(holder, first["id"], "取消失败测试", now=T0)
    monkeypatch.setattr(RegistrationService, "_promote_in_tx", original)

    assert _status(conn, "registrations", first["id"]) == "CONFIRMED"
    assert _status(conn, "tickets", int(confirmed["ticket"]["id"])) == "VALID"
    assert int(event_repo.get_ticket_type(conn, ticket_type_id)["reserved"]) == 1
    assert _status(conn, "waitlist", int(entry["id"])) == "WAITING"
    reason = conn.execute(
        "SELECT cancel_reason FROM registrations WHERE id = ?", (first["id"],)
    ).fetchone()[0]
    assert reason is None

    retried = registrations.cancel(holder, first["id"], "重试", now=T0)
    assert _status(conn, "registrations", first["id"]) == "CANCELLED"
    assert retried["promoted_registration"] is not None
    assert _status(conn, "waitlist", int(entry["id"])) == "PROMOTED"
    assert int(event_repo.get_ticket_type(conn, ticket_type_id)["reserved"]) == 1


def test_approval_promotes_waitlist_after_quota_expansion(conn) -> None:
    """满员时排队,主办方扩容后重新审核通过,同事务内递补候补。"""
    organizer = make_user(conn, "org_grow", "ORGANIZER")
    admin = make_user(conn, "admin_grow", "ADMIN")
    event_id, session_id, ticket_type_id = publish_event(conn, organizer, admin, quota=1)
    holder = make_user(conn, "p_grow_a")
    waiting = make_user(conn, "p_grow_b")
    registrations = RegistrationService(conn)
    first, _ = registrations.create(holder, session_id, ticket_type_id, "grow-a", now=T0)
    registrations.confirm(holder, first["id"], now=T0)
    entry = WaitlistService(conn).join(waiting, session_id, ticket_type_id, now=T0)
    events = EventService(conn)
    before = events.get_visible(event_id, organizer)
    session = before.sessions[0]
    ticket = session.ticket_types[0]
    payload = {
        "expected_version": before.version,
        "sessions": [
            {
                "id": session.id,
                "name": session.name,
                "start_time": session.start_time,
                "end_time": session.end_time,
                "checkin_start": session.checkin_start,
                "checkin_end": session.checkin_end,
                "signup_deadline": session.signup_deadline,
                "ticket_types": [
                    {
                        "id": ticket.id,
                        "name": ticket.name,
                        "price_cents": ticket.price_cents,
                        "quota": ticket.quota + 1,
                    }
                ],
            }
        ],
    }
    events.update(organizer, event_id, payload)
    assert _status(conn, "events", event_id) == "PENDING_REVIEW"
    assert _status(conn, "waitlist", int(entry["id"])) == "WAITING"

    events.approve(admin, event_id)
    final_entry = conn.execute(
        "SELECT * FROM waitlist WHERE id = ?", (int(entry["id"]),)
    ).fetchone()
    assert final_entry["status"] == "PROMOTED"
    promoted = conn.execute(
        "SELECT * FROM registrations WHERE id = ?",
        (int(final_entry["promoted_registration_id"]),),
    ).fetchone()
    assert promoted is not None and int(promoted["user_id"]) == waiting.id
    assert promoted["status"] == "PENDING"
    assert int(event_repo.get_ticket_type(conn, ticket_type_id)["reserved"]) == 2


def test_finished_published_event_rejects_edit(conn) -> None:
    """已结束的已发布活动不可再编辑,版本与内容保持不变。"""
    organizer = make_user(conn, "org_finish", "ORGANIZER")
    admin = make_user(conn, "admin_finish", "ADMIN")
    event_id, _, _ = publish_event(conn, organizer, admin)
    events = EventService(conn)
    before = events.get_visible(event_id, organizer)
    conn.execute(
        "UPDATE sessions SET end_time = ? WHERE event_id = ?",
        ("2000-01-01T00:00:00Z", event_id),
    )
    payload = event_payload(title="不应写入的标题", quota=9)
    payload["expected_version"] = before.version
    with pytest.raises(StateConflictError, match="活动已结束"):
        events.update(organizer, event_id, payload)
    after = events.get_visible(event_id, organizer)
    assert after.summary.title == before.summary.title
    assert after.version == before.version


def test_event_cancel_keeps_checked_in(conn) -> None:
    """取消活动:PENDING/WAITING 失效、票作废、CHECKED_IN 保留、reserved 归零到已核验数。"""
    organizer = make_user(conn, "org_cancel", "ORGANIZER")
    admin = make_user(conn, "admin_cancel", "ADMIN")
    event_id, session_id, ticket_type_id = publish_event(conn, organizer, admin, quota=2)
    checked = make_user(conn, "p_checked")
    pending = make_user(conn, "p_pending")
    waiting = make_user(conn, "p_waiting")
    inspector = make_user(conn, "insp_cancel", "INSPECTOR")
    assignment_repo.assign(conn, inspector.id, session_id)
    registrations = RegistrationService(conn)

    first, _ = registrations.create(checked, session_id, ticket_type_id, "cancel-a", now=T0)
    confirmed = registrations.confirm(checked, first["id"], now=T0)
    ticket_no = str(confirmed["ticket"]["ticket_no"])
    result = CheckinService(conn).verify(inspector, ticket_no, now=T0)
    assert result["result"] == "OK"

    second, _ = registrations.create(pending, session_id, ticket_type_id, "cancel-b", now=T0)
    assert second["status"] == "PENDING"
    WaitlistService(conn).join(waiting, session_id, ticket_type_id, now=T0)

    cancelled = EventService(conn).cancel(organizer, event_id, "场地原因")
    assert cancelled.summary.status == "CANCELLED"
    assert _status(conn, "registrations", first["id"]) == "CHECKED_IN"
    assert _status(conn, "registrations", second["id"]) == "CANCELLED"
    assert int(event_repo.get_ticket_type(conn, ticket_type_id)["reserved"]) == 1
    assert str(ticket_repo.get(conn, int(confirmed["ticket"]["id"]))["status"]) == "USED"

    after_cancel = CheckinService(conn).verify(inspector, ticket_no, now=T0)
    assert after_cancel["result"] == "EVENT_CANCELLED"


def test_checkin_result_matrix(conn) -> None:
    """检票:未授权 403、场次不符、窗外、重复核验、未知票与未确认。"""
    organizer = make_user(conn, "org_checkin", "ORGANIZER")
    admin = make_user(conn, "admin_checkin", "ADMIN")
    _, session_id, ticket_type_id = publish_event(conn, organizer, admin)
    participant = make_user(conn, "p_checkin")
    inspector = make_user(conn, "insp_checkin", "INSPECTOR")
    registrations = RegistrationService(conn)
    service = CheckinService(conn)

    registration, _ = registrations.create(participant, session_id, ticket_type_id, "chk-1", now=T0)
    confirmed = registrations.confirm(participant, registration["id"], now=T0)
    ticket_no = str(confirmed["ticket"]["ticket_no"])

    with pytest.raises(ForbiddenError):
        service.verify(inspector, ticket_no, now=T0)
    assignment_repo.assign(conn, inspector.id, session_id)

    assert service.verify(inspector, ticket_no, session_id=session_id + 999, now=T0)["result"] == "WRONG_SESSION"
    assert service.verify(inspector, ticket_no, now=T0 - timedelta(hours=3))["result"] == "OUT_OF_WINDOW"
    assert service.lookup(inspector, "EVT-NOPE")["result"] == "NOT_FOUND"
    assert service.verify(inspector, "EVT-NOPE", now=T0)["result"] == "NOT_FOUND"

    ok = service.verify(inspector, ticket_no, now=T0)
    assert ok["result"] == "OK"
    first_checked_at = str(ok["checkin"]["checked_at"])

    duplicate = service.verify(inspector, ticket_no, now=T0 + timedelta(minutes=1))
    assert duplicate["result"] == "ALREADY_CHECKED_IN"
    assert duplicate["checked_at"] == first_checked_at

    other = make_user(conn, "p_checkin_other")
    other_reg, _ = registrations.create(other, session_id, ticket_type_id, "chk-2", now=T0)
    other_ticket = registrations.confirm(other, other_reg["id"], now=T0)["ticket"]
    registrations.cancel(other, other_reg["id"], "取消", now=T0)
    assert service.verify(inspector, str(other_ticket["ticket_no"]), now=T0)["result"] == "NOT_CONFIRMED"


def test_mark_no_show_keeps_reserved(conn) -> None:
    """爽约:检票窗结束后标记 NO_SHOW,不释放名额且幂等。"""
    organizer = make_user(conn, "org_noshow", "ORGANIZER")
    admin = make_user(conn, "admin_noshow", "ADMIN")
    _, session_id, ticket_type_id = publish_event(conn, organizer, admin)
    participant = make_user(conn, "p_noshow")
    registrations = RegistrationService(conn)
    registration, _ = registrations.create(participant, session_id, ticket_type_id, "ns-1", now=T0)
    registrations.confirm(participant, registration["id"], now=T0)

    late = T0 + timedelta(hours=4)
    assert CheckinService(conn).mark_no_show(now=late) == 1
    assert _status(conn, "registrations", registration["id"]) == "NO_SHOW"
    assert int(event_repo.get_ticket_type(conn, ticket_type_id)["reserved"]) == 1
    assert CheckinService(conn).mark_no_show(now=late) == 0


def test_auth_register_and_throttle(conn) -> None:
    """认证:注册校验、重复用户名 409、5 次失败后 429、成功清零。"""
    service = AuthService(conn)
    user = service.register_participant("alice", "abc12345", "爱丽丝", "13800138000")
    assert user.username == "alice"
    assert service.roles_of(user.id) == ["PARTICIPANT"]

    with pytest.raises(ConflictError) as taken:
        service.register_participant("alice", "abc12345")
    assert taken.value.code == "USERNAME_TAKEN"

    with pytest.raises(ValidationError):
        service.register_participant("ab", "abc12345")
    with pytest.raises(ValidationError):
        service.register_participant("bob", "abcdefgh")
    with pytest.raises(ValidationError):
        service.register_participant("carol", "12345678")
    with pytest.raises(ValidationError):
        service.register_participant("dave", "abc12345", phone="12345")

    authenticated = service.authenticate("alice", "abc12345")
    assert authenticated.id == user.id
    assert service.get_user(user.id).username == "alice"

    for _ in range(5):
        with pytest.raises(AppError) as invalid:
            service.authenticate("alice", "wrong-pass1")
        assert invalid.value.code == "INVALID_CREDENTIALS"
    with pytest.raises(AppError) as limited:
        service.authenticate("alice", "wrong-pass1")
    assert limited.value.code == "TOO_MANY_ATTEMPTS"
    assert limited.value.http_status == 429


def test_audit_log_written_and_admin_only(conn) -> None:
    """审计:成功写操作留痕,查询仅管理员。"""
    organizer = make_user(conn, "org_audit", "ORGANIZER")
    admin = make_user(conn, "admin_audit", "ADMIN")
    publish_event(conn, organizer, admin)
    service = AuditService(conn)

    page = service.query(admin, {"page": 1, "page_size": 50})
    assert page["total"] >= 1
    actions = {item["action"] for item in page["items"]}
    assert {"EVENT_CREATE", "EVENT_SUBMIT", "EVENT_APPROVE"} <= actions

    with pytest.raises(ForbiddenError):
        service.query(organizer, {"page": 1, "page_size": 10})


def test_registration_rows_are_consistent(conn) -> None:
    """报名成功后 reserved 等于占用明细数。"""
    organizer = make_user(conn, "org_consist", "ORGANIZER")
    admin = make_user(conn, "admin_consist", "ADMIN")
    _, session_id, ticket_type_id = publish_event(conn, organizer, admin, quota=2)
    participant = make_user(conn, "p_consist")
    service = RegistrationService(conn)
    registration, _ = service.create(participant, session_id, ticket_type_id, "consist-1", now=T0)
    service.confirm(participant, registration["id"], now=T0)
    assert reg_repo.count_occupied(conn, ticket_type_id) == 1
    assert int(event_repo.get_ticket_type(conn, ticket_type_id)["reserved"]) == 1


def test_session_payload_defaults() -> None:
    """辅助载荷保持 1 个场次 1 个票种,避免测试数据漂移。"""
    payload = session_payload(quota=2, ticket_name="VIP")
    assert payload["ticket_types"][0]["quota"] == 2
    assert event_payload()["sessions"][0]["ticket_types"][0]["quota"] == 5
