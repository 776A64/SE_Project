"""仓储层 CRUD、唯一约束、并发占位与乐观锁的测试。"""

from __future__ import annotations

import sqlite3
import threading
from datetime import timedelta
from typing import Any

import pytest

from app.clock import to_iso, utc_now
from app.db import connect, transaction
from app.errors import StateConflictError
from app.repositories import (
    checkin_assignments,
    checkins,
    events,
    logs,
    registrations,
    tickets,
    users,
    waitlist,
)
from app.repositories.events import release, try_reserve


def _future(seconds: int = 3600) -> str:
    """返回未来某个 UTC 时间字符串。"""
    return to_iso(utc_now() + timedelta(seconds=seconds))


def _create_user(conn: sqlite3.Connection, username: str, role: str | None = None) -> sqlite3.Row:
    """创建用户并按需授予角色。"""
    user = users.create(conn, username, "hash", f"{username}昵称")
    if role is not None:
        users.add_role(conn, int(user["id"]), role)
    return user


def _create_event(
    conn: sqlite3.Connection,
    organizer_id: int,
    title: str = "城市音乐会",
    status: str = "PUBLISHED",
    description: str = "一场测试活动",
) -> sqlite3.Row:
    """创建活动。"""
    return events.insert(
        conn,
        organizer_id,
        {
            "title": title,
            "type": "音乐",
            "city": "上海",
            "venue": "东方艺术中心",
            "description": description,
            "status": status,
        },
    )


def _create_session(conn: sqlite3.Connection, event_id: int) -> sqlite3.Row:
    """创建未来场次。"""
    return events.insert_session(
        conn,
        event_id,
        {
            "name": "晚场",
            "start_time": _future(7200),
            "end_time": _future(10800),
            "checkin_start": _future(5400),
            "checkin_end": _future(9000),
            "signup_deadline": _future(3600),
        },
    )


def _create_ticket_type(
    conn: sqlite3.Connection,
    session_id: int,
    quota: int = 10,
    price_cents: int = 12800,
) -> sqlite3.Row:
    """创建票种。"""
    return events.insert_ticket_type(conn, session_id, "普通票", price_cents, quota)


def _create_booking(
    conn: sqlite3.Connection,
    username: str = "alice",
    quota: int = 10,
) -> dict[str, int]:
    """创建用户、活动、场次、票种与一条报名,返回主键。"""
    user = _create_user(conn, username, "PARTICIPANT")
    event = _create_event(conn, int(user["id"]))
    session = _create_session(conn, int(event["id"]))
    ticket_type = _create_ticket_type(conn, int(session["id"]), quota=quota)
    registration = registrations.insert(
        conn,
        {
            "user_id": int(user["id"]),
            "event_id": int(event["id"]),
            "session_id": int(session["id"]),
            "ticket_type_id": int(ticket_type["id"]),
            "idempotency_key": f"idem-{username}",
            "expires_at": _future(900),
        },
    )
    return {
        "user_id": int(user["id"]),
        "event_id": int(event["id"]),
        "session_id": int(session["id"]),
        "ticket_type_id": int(ticket_type["id"]),
        "registration_id": int(registration["id"]),
    }


def test_user_crud_and_roles(conn: sqlite3.Connection) -> None:
    """用户创建、查询、角色授予与资料更新应正确。"""
    created = users.create(conn, "alice", "hash", "爱丽丝", phone="13800000000")
    assert created["id"] == 1
    assert users.get(conn, 1)["username"] == "alice"
    assert users.get_by_username(conn, "alice")["display_name"] == "爱丽丝"
    assert users.get(conn, 999) is None
    assert users.list_roles(conn, 1) == []
    users.add_role(conn, 1, "PARTICIPANT")
    users.add_role(conn, 1, "ORGANIZER")
    users.add_role(conn, 1, "PARTICIPANT")
    assert users.list_roles(conn, 1) == ["ORGANIZER", "PARTICIPANT"]
    updated = users.update_profile(conn, 1, {"display_name": "新名字", "phone": None})
    assert updated["display_name"] == "新名字"
    assert updated["phone"] is None
    assert len(users.list_all(conn)) == 1
    with pytest.raises(ValueError, match="不支持的"):
        users.update_profile(conn, 1, {"username": "bob"})


def test_event_crud_and_optimistic_lock(conn: sqlite3.Connection) -> None:
    """活动插入、查询、乐观锁更新与版本冲突应正确。"""
    organizer = _create_user(conn, "organizer", "ORGANIZER")
    event = _create_event(conn, int(organizer["id"]))
    assert event["status"] == "PUBLISHED"
    assert event["version"] == 0
    assert events.get(conn, int(event["id"]))["title"] == "城市音乐会"
    updated = events.update(
        conn,
        int(event["id"]),
        expected_version=0,
        fields={"title": "改名后的音乐会", "promo_paid": 1},
    )
    assert updated["title"] == "改名后的音乐会"
    assert updated["version"] == 1
    with pytest.raises(StateConflictError) as excinfo:
        events.update(conn, int(event["id"]), 0, {"title": "过期写入"})
    assert excinfo.value.code == "STATE_CONFLICT"
    assert events.get(conn, int(event["id"]))["title"] == "改名后的音乐会"
    assert events.bump_version(conn, int(event["id"]), expected_version=1) is True
    assert events.bump_version(conn, int(event["id"]), expected_version=1) is False
    assert events.get(conn, int(event["id"]))["version"] == 2
    assert len(events.list_by_organizer(conn, int(organizer["id"]))) == 1
    assert len(events.list_by_status(conn, "PUBLISHED")) == 1
    assert events.list_by_status(conn, "DRAFT") == []


def test_event_search_filters_and_paging(conn: sqlite3.Connection) -> None:
    """活动搜索支持关键词、类型、城市、余票与分页。"""
    organizer = _create_user(conn, "organizer", "ORGANIZER")
    event = _create_event(conn, int(organizer["id"]))
    session = _create_session(conn, int(event["id"]))
    _create_ticket_type(conn, int(session["id"]), quota=2, price_cents=9900)
    rows, total = events.search(conn, {"keyword": "音乐会"})
    assert total == 1
    assert rows[0]["title"] == "城市音乐会"
    assert rows[0]["next_start"] is not None
    assert rows[0]["min_price"] == 9900
    rows, total = events.search(conn, {"city": "北京"})
    assert (total, rows) == (0, [])
    rows, total = events.search(conn, {"type": "音乐", "has_tickets": True, "now": _future(0)})
    assert total == 1
    rows, total = events.search(
        conn,
        {"page": 1, "page_size": 1, "sort": "price_asc", "has_tickets": "false"},
    )
    assert total == 1
    assert len(rows) == 1
    rows, total = events.search(conn, {"page": 2, "page_size": 1})
    assert (total, rows) == (1, [])


def test_event_search_escapes_like_wildcards(conn: sqlite3.Connection) -> None:
    """关键词中的 % 和 _ 应按字面匹配,而不是当作通配符。"""
    organizer = _create_user(conn, "organizer", "ORGANIZER")
    _create_event(conn, int(organizer["id"]), title="100% 音乐节")
    _create_event(conn, int(organizer["id"]), title="会员_专场", description="下划线标题")
    _create_event(conn, int(organizer["id"]), description="打折 50% 起")
    rows, total = events.search(conn, {"keyword": "%"})
    assert total == 2
    assert {row["title"] for row in rows} == {"100% 音乐节", "城市音乐会"}
    rows, total = events.search(conn, {"keyword": "_"})
    assert total == 1
    assert rows[0]["title"] == "会员_专场"
    rows, total = events.search(conn, {"keyword": "\\"})
    assert (total, rows) == (0, [])


def test_registration_crud_and_partial_unique(conn: sqlite3.Connection) -> None:
    """报名 CRUD 与同用户同场次有效报名唯一约束应生效。"""
    ids = _create_booking(conn)
    registration = registrations.get(conn, ids["registration_id"])
    assert registration is not None
    assert registration["status"] == "PENDING"
    assert registrations.get_for_update(conn, ids["registration_id"]) is not None
    assert registrations.find_active(conn, ids["user_id"], ids["session_id"]) is not None
    assert registrations.find_by_idempotency(conn, "idem-alice") is not None
    assert registrations.count_occupied(conn, ids["ticket_type_id"]) == 1
    assert len(registrations.list_for_session(conn, ids["session_id"])) == 1
    assert len(registrations.list_for_event(conn, ids["event_id"])) == 1
    assert len(registrations.list_mine(conn, ids["user_id"])) == 1
    with pytest.raises(sqlite3.IntegrityError):
        registrations.insert(
            conn,
            {
                "user_id": ids["user_id"],
                "event_id": ids["event_id"],
                "session_id": ids["session_id"],
                "ticket_type_id": ids["ticket_type_id"],
                "idempotency_key": "idem-second",
                "expires_at": _future(900),
            },
        )
    assert registrations.update_status(
        conn,
        ids["registration_id"],
        "PENDING",
        "CANCELLED",
        cancelled_at=_future(0),
        cancel_reason="用户取消",
    )
    assert registrations.find_active(conn, ids["user_id"], ids["session_id"]) is None
    assert registrations.count_occupied(conn, ids["ticket_type_id"]) == 0
    assert registrations.update_status(conn, ids["registration_id"], "PENDING", "CONFIRMED") is False
    replacement = registrations.insert(
        conn,
        {
            "user_id": ids["user_id"],
            "event_id": ids["event_id"],
            "session_id": ids["session_id"],
            "ticket_type_id": ids["ticket_type_id"],
            "idempotency_key": "idem-replacement",
            "expires_at": _future(900),
        },
    )
    assert replacement["status"] == "PENDING"


def test_expired_candidates(conn: sqlite3.Connection) -> None:
    """仅到期的 PENDING 报名应进入过期候选。"""
    ids = _create_booking(conn)
    registrations.update_status(
        conn,
        ids["registration_id"],
        "PENDING",
        "EXPIRED",
        cancelled_at=_future(0),
    )
    other = _create_user(conn, "bob", "PARTICIPANT")
    event = _create_event(conn, int(other["id"]))
    session = _create_session(conn, int(event["id"]))
    ticket_type = _create_ticket_type(conn, int(session["id"]))
    registrations.insert(
        conn,
        {
            "user_id": int(other["id"]),
            "event_id": int(event["id"]),
            "session_id": int(session["id"]),
            "ticket_type_id": int(ticket_type["id"]),
            "idempotency_key": "idem-expired",
            "expires_at": "2020-01-01T00:00:00Z",
        },
    )
    candidates = registrations.list_expired_candidates(conn, _future(0), 10)
    assert len(candidates) == 1
    assert candidates[0]["idempotency_key"] == "idem-expired"


def test_try_reserve_concurrency(conn: sqlite3.Connection, app: Any) -> None:
    """10 线程竞争 5 个名额时只能成功 5 次且 reserved 为 5。"""
    organizer = _create_user(conn, "organizer", "ORGANIZER")
    event = _create_event(conn, int(organizer["id"]))
    session = _create_session(conn, int(event["id"]))
    ticket_type = _create_ticket_type(conn, int(session["id"]), quota=5)
    ticket_type_id = int(ticket_type["id"])
    db_path = str(app.config["DB_PATH"])
    barrier = threading.Barrier(10)
    lock = threading.Lock()
    results: list[bool] = []

    def worker() -> None:
        connection = connect(db_path)
        try:
            barrier.wait(timeout=10)
            with transaction(conn=connection):
                granted = try_reserve(connection, ticket_type_id)
            with lock:
                results.append(granted)
        finally:
            connection.close()

    threads = [threading.Thread(target=worker) for _ in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert all(not thread.is_alive() for thread in threads)
    assert sum(results) == 5
    assert len(results) == 10
    row = events.get_ticket_type(conn, ticket_type_id)
    assert row is not None
    assert row["reserved"] == 5
    assert try_reserve(conn, ticket_type_id) is False


def test_release_never_negative(conn: sqlite3.Connection) -> None:
    """释放名额不应把 reserved 降为负数。"""
    organizer = _create_user(conn, "organizer", "ORGANIZER")
    event = _create_event(conn, int(organizer["id"]))
    session = _create_session(conn, int(event["id"]))
    ticket_type = _create_ticket_type(conn, int(session["id"]), quota=2)
    ticket_type_id = int(ticket_type["id"])
    assert try_reserve(conn, ticket_type_id) is True
    assert try_reserve(conn, ticket_type_id) is True
    assert try_reserve(conn, ticket_type_id) is False
    assert release(conn, ticket_type_id) is True
    assert release(conn, ticket_type_id) is True
    assert release(conn, ticket_type_id) is False
    row = events.get_ticket_type(conn, ticket_type_id)
    assert row is not None
    assert row["reserved"] == 0


def test_waitlist_flow(conn: sqlite3.Connection) -> None:
    """候补入队、队首、重复约束与状态更新应正确。"""
    ids = _create_booking(conn)
    entry = waitlist.insert(
        conn,
        {
            "user_id": ids["user_id"],
            "event_id": ids["event_id"],
            "session_id": ids["session_id"],
            "ticket_type_id": ids["ticket_type_id"],
        },
    )
    assert entry["status"] == "WAITING"
    assert waitlist.find_waiting(conn, ids["user_id"], ids["ticket_type_id"]) is not None
    assert waitlist.head_waiting(conn, ids["ticket_type_id"])["id"] == entry["id"]
    assert waitlist.count_waiting(conn, ids["ticket_type_id"]) == 1
    assert len(waitlist.list_mine(conn, ids["user_id"])) == 1
    with pytest.raises(sqlite3.IntegrityError):
        waitlist.insert(
            conn,
            {
                "user_id": ids["user_id"],
                "event_id": ids["event_id"],
                "session_id": ids["session_id"],
                "ticket_type_id": ids["ticket_type_id"],
            },
        )
    assert waitlist.mark(
        conn,
        int(entry["id"]),
        "PROMOTED",
        promoted_registration_id=ids["registration_id"],
    )
    assert waitlist.count_waiting(conn, ids["ticket_type_id"]) == 0
    assert waitlist.head_waiting(conn, ids["ticket_type_id"]) is None
    again = waitlist.insert(
        conn,
        {
            "user_id": ids["user_id"],
            "event_id": ids["event_id"],
            "session_id": ids["session_id"],
            "ticket_type_id": ids["ticket_type_id"],
        },
    )
    assert again["status"] == "WAITING"


def test_ticket_and_checkin(conn: sqlite3.Connection) -> None:
    """票券唯一性、核验记录与统计应正确。"""
    ids = _create_booking(conn)
    ticket = tickets.insert(
        conn,
        {
            "registration_id": ids["registration_id"],
            "ticket_no": "T202601010001",
            "qr_token": "qr-token-1",
        },
    )
    assert tickets.exists_no(conn, "T202601010001") is True
    assert tickets.exists_no(conn, "T-NOT-EXIST") is False
    assert tickets.get_by_no(conn, "T202601010001")["id"] == ticket["id"]
    assert tickets.get_by_registration(conn, ids["registration_id"]) is not None
    assert len(tickets.list_by_user(conn, ids["user_id"])) == 1
    with pytest.raises(sqlite3.IntegrityError):
        tickets.insert(
            conn,
            {
                "registration_id": ids["registration_id"],
                "ticket_no": "T202601010002",
                "qr_token": "qr-token-2",
            },
        )
    operator = _create_user(conn, "inspector", "INSPECTOR")
    checkin = checkins.insert(
        conn,
        {
            "ticket_id": int(ticket["id"]),
            "registration_id": ids["registration_id"],
            "operator_id": int(operator["id"]),
            "session_id": ids["session_id"],
            "result": "OK",
            "note": "正常入场",
        },
    )
    assert checkins.get_by_ticket(conn, int(ticket["id"]))["id"] == checkin["id"]
    assert len(checkins.list_recent(conn, [ids["session_id"]])) == 1
    assert checkins.list_recent(conn, []) == []
    assert checkins.count_for_event(conn, ids["event_id"]) == 1
    with pytest.raises(sqlite3.IntegrityError):
        checkins.insert(
            conn,
            {
                "ticket_id": int(ticket["id"]),
                "registration_id": ids["registration_id"],
                "operator_id": int(operator["id"]),
                "session_id": ids["session_id"],
                "result": "DUPLICATE",
            },
        )


def test_operation_logs_query(conn: sqlite3.Connection) -> None:
    """日志写入与按动作、时间、分页倒序查询应正确。"""
    actor = _create_user(conn, "admin", "ADMIN")
    for index in range(3):
        logs.insert(
            conn,
            {
                "actor_id": int(actor["id"]),
                "actor_role": "ADMIN",
                "object_type": "EVENT",
                "object_id": index + 1,
                "action": "APPROVE" if index < 2 else "REJECT",
                "created_at": f"2026-01-0{index + 1}T00:00:00Z",
            },
        )
    rows, total = logs.query(conn, {})
    assert total == 3
    assert [row["created_at"] for row in rows] == [
        "2026-01-03T00:00:00Z",
        "2026-01-02T00:00:00Z",
        "2026-01-01T00:00:00Z",
    ]
    rows, total = logs.query(conn, {"action": "APPROVE"})
    assert total == 2
    rows, total = logs.query(conn, {"action": "REJECT", "object_type": "EVENT"})
    assert total == 1
    assert rows[0]["actor_name"] == "admin昵称"
    rows, total = logs.query(conn, {"page": 2, "page_size": 2})
    assert total == 3
    assert len(rows) == 1
    rows, total = logs.query(conn, {"date_from": "2026-01-02T00:00:00Z"})
    assert total == 2


def test_checkin_assignments(conn: sqlite3.Connection) -> None:
    """检票场次分配应幂等且可列举。"""
    ids = _create_booking(conn)
    inspector = _create_user(conn, "inspector", "INSPECTOR")
    assert checkin_assignments.assign(conn, int(inspector["id"]), ids["session_id"]) is True
    assert checkin_assignments.assign(conn, int(inspector["id"]), ids["session_id"]) is False
    assert checkin_assignments.is_assigned(conn, int(inspector["id"]), ids["session_id"]) is True
    assert checkin_assignments.list_session_ids(conn, int(inspector["id"])) == [
        ids["session_id"]
    ]
    assert len(checkin_assignments.list_assignments(conn, ids["session_id"])) == 1
    assert checkin_assignments.unassign(conn, int(inspector["id"]), ids["session_id"]) is True
    assert checkin_assignments.is_assigned(conn, int(inspector["id"]), ids["session_id"]) is False
