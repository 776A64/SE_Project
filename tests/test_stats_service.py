"""统计服务与聚合仓储的测试。"""

from __future__ import annotations

import sqlite3
from datetime import timedelta
from typing import Any

import pytest
from flask import Flask

from app.clock import to_iso, utc_now
from app.errors import AuthError, ForbiddenError, NotFoundError, ValidationError
from app.models import CurrentUser
from app.repositories import checkins, events, registrations, tickets, users, waitlist
from app.repositories import stats as stats_repo
from app.services.stats_service import StatsService


@pytest.fixture(autouse=True)
def _app_context(app: Flask):
    """服务层通过 db.get_db() 取连接，所有用例需在应用上下文中运行。"""
    with app.app_context():
        yield


def _user(
    conn: sqlite3.Connection,
    username: str,
    display_name: str,
    phone: str | None = None,
) -> int:
    """创建用户并返回主键。"""
    row = users.create(conn, username, "hash", display_name, phone=phone)
    return int(row["id"])


def _seed(conn: sqlite3.Connection) -> dict[str, Any]:
    """构造 2 活动、3 场次、4 票种、6 报名、2 核验、1 候补的数据集。"""
    owner = _user(conn, "owner", "组织者甲", "13800000001")
    other = _user(conn, "other", "组织者乙", "13800000002")
    now = utc_now().replace(microsecond=0)

    def days_ago(days: int) -> str:
        return to_iso(now - timedelta(days=days))

    event_a = events.insert(
        conn,
        owner,
        {
            "title": "统计测试音乐节",
            "type": "音乐",
            "city": "上海",
            "venue": "新天地",
            "cover_color": "#ff8800",
            "status": "PUBLISHED",
        },
    )
    event_b = events.insert(
        conn,
        other,
        {
            "title": "统计测试展览",
            "type": "展览",
            "city": "上海",
            "venue": "西岸",
            "status": "DRAFT",
        },
    )
    session_1 = events.insert_session(
        conn,
        int(event_a["id"]),
        {
            "name": "晚场",
            "start_time": "2026-12-20T11:00:00Z",
            "end_time": "2026-12-20T13:00:00Z",
            "checkin_start": "2026-12-20T10:00:00Z",
            "checkin_end": "2026-12-20T11:30:00Z",
            "signup_deadline": "2026-12-19T00:00:00Z",
        },
    )
    session_2 = events.insert_session(
        conn,
        int(event_a["id"]),
        {
            "name": "下午场",
            "start_time": "2026-12-20T15:00:00Z",
            "end_time": "2026-12-20T17:00:00Z",
            "checkin_start": "2026-12-20T14:00:00Z",
            "checkin_end": "2026-12-20T15:30:00Z",
            "signup_deadline": "2026-12-19T00:00:00Z",
        },
    )
    session_3 = events.insert_session(
        conn,
        int(event_b["id"]),
        {
            "name": "上午场",
            "start_time": "2026-12-21T02:00:00Z",
            "end_time": "2026-12-21T04:00:00Z",
            "checkin_start": "2026-12-21T01:00:00Z",
            "checkin_end": "2026-12-21T02:30:00Z",
            "signup_deadline": "2026-12-20T00:00:00Z",
        },
    )
    type_1 = events.insert_ticket_type(conn, int(session_1["id"]), "普通票", 6800, 10)
    type_2 = events.insert_ticket_type(conn, int(session_1["id"]), "VIP票", 12800, 5)
    type_3 = events.insert_ticket_type(conn, int(session_2["id"]), "学生票", 0, 20)
    type_4 = events.insert_ticket_type(conn, int(session_3["id"]), "展览票", 5000, 8)

    buyer_1 = _user(conn, "buyer1", "张三", "13900000001")
    buyer_2 = _user(conn, "buyer2", "李四", "13900000002")
    buyer_3 = _user(conn, "buyer3", "王五", "13900000003")
    buyer_4 = _user(conn, "buyer4", "赵六", "13900000004")
    buyer_5 = _user(conn, "buyer5", "孙七", "13900000005")
    buyer_6 = _user(conn, "buyer6", "周八", "13900000006")
    buyer_7 = _user(conn, "buyer7", "吴九", "13900000007")

    def add_registration(
        index: int,
        buyer: int,
        event_id: int,
        session_id: int,
        ticket_type_id: int,
        status: str,
        created_at: str,
    ) -> int:
        row = registrations.insert(
            conn,
            {
                "user_id": buyer,
                "event_id": event_id,
                "session_id": session_id,
                "ticket_type_id": ticket_type_id,
                "status": status,
                "idempotency_key": f"idem-{index}",
                "created_at": created_at,
                "expires_at": to_iso(now + timedelta(minutes=15)),
            },
        )
        return int(row["id"])

    registration_1 = add_registration(
        1, buyer_1, int(event_a["id"]), int(session_1["id"]), int(type_1["id"]),
        "PENDING", days_ago(3),
    )
    registration_2 = add_registration(
        2, buyer_2, int(event_a["id"]), int(session_1["id"]), int(type_2["id"]),
        "CONFIRMED", days_ago(3),
    )
    registration_3 = add_registration(
        3, buyer_3, int(event_a["id"]), int(session_2["id"]), int(type_3["id"]),
        "CHECKED_IN", days_ago(1),
    )
    registration_4 = add_registration(
        4, buyer_4, int(event_a["id"]), int(session_2["id"]), int(type_3["id"]),
        "NO_SHOW", days_ago(0),
    )
    registration_5 = add_registration(
        5, buyer_5, int(event_b["id"]), int(session_3["id"]), int(type_4["id"]),
        "CANCELLED", days_ago(0),
    )
    registration_6 = add_registration(
        6, buyer_6, int(event_b["id"]), int(session_3["id"]), int(type_4["id"]),
        "EXPIRED", days_ago(0),
    )
    conn.execute(
        "UPDATE registrations SET confirmed_at = ? WHERE id IN (?, ?, ?)",
        (days_ago(3), registration_2, registration_3, registration_4),
    )
    conn.execute(
        "UPDATE registrations SET cancelled_at = ? WHERE id = ?",
        (days_ago(0), registration_5),
    )

    ticket_2 = tickets.insert(
        conn,
        {"registration_id": registration_2, "ticket_no": "TK-0002", "qr_token": "qr-0002"},
    )
    ticket_3 = tickets.insert(
        conn,
        {"registration_id": registration_3, "ticket_no": "TK-0003", "qr_token": "qr-0003"},
    )
    checkins.insert(
        conn,
        {
            "ticket_id": int(ticket_2["id"]),
            "registration_id": registration_2,
            "operator_id": owner,
            "session_id": int(session_1["id"]),
            "checked_at": days_ago(0),
            "result": "OK",
        },
    )
    checkins.insert(
        conn,
        {
            "ticket_id": int(ticket_3["id"]),
            "registration_id": registration_3,
            "operator_id": owner,
            "session_id": int(session_2["id"]),
            "checked_at": days_ago(0),
            "result": "OK",
        },
    )
    waitlist.insert(
        conn,
        {
            "user_id": buyer_7,
            "event_id": int(event_b["id"]),
            "session_id": int(session_3["id"]),
            "ticket_type_id": int(type_4["id"]),
            "status": "WAITING",
            "joined_at": days_ago(0),
        },
    )
    for ticket_type_id, reserved in (
        (int(type_1["id"]), 1),
        (int(type_2["id"]), 1),
        (int(type_3["id"]), 2),
        (int(type_4["id"]), 0),
    ):
        conn.execute(
            "UPDATE ticket_types SET reserved = ? WHERE id = ?",
            (reserved, ticket_type_id),
        )
    return {
        "owner_id": owner,
        "other_id": other,
        "event_a": int(event_a["id"]),
        "event_b": int(event_b["id"]),
        "session_1": int(session_1["id"]),
        "session_2": int(session_2["id"]),
        "session_3": int(session_3["id"]),
        "type_1": int(type_1["id"]),
        "type_2": int(type_2["id"]),
        "type_3": int(type_3["id"]),
        "type_4": int(type_4["id"]),
        "registration_1": registration_1,
        "registration_2": registration_2,
        "registration_3": registration_3,
        "registration_4": registration_4,
        "registration_5": registration_5,
        "registration_6": registration_6,
        "now": now,
    }


@pytest.fixture()
def dataset(conn: sqlite3.Connection) -> dict[str, Any]:
    """公共数据集。"""
    return _seed(conn)


def _organizer(owner_id: int) -> CurrentUser:
    return CurrentUser(id=owner_id, display_name="组织者甲", roles=["ORGANIZER"])


def _admin() -> CurrentUser:
    return CurrentUser(id=999, display_name="平台管理员", roles=["ADMIN"])


def test_repository_summary_by_event(
    conn: sqlite3.Connection,
    dataset: dict[str, Any],
) -> None:
    """仓储 summary 按活动过滤，并给出有效报名与全量报名两个口径。"""
    summary = stats_repo.summary(conn, dataset["event_a"])
    assert summary == {
        "events": 1,
        "published": 1,
        "registrations": 4,
        "registrations_total": 4,
        "confirmed": 3,
        "checked_in": 1,
        "cancelled": 0,
        "waitlist": 0,
        "checkin_rate": 0.3333,
    }
    summary_b = stats_repo.summary(conn, dataset["event_b"])
    assert summary_b == {
        "events": 1,
        "published": 0,
        "registrations": 0,
        "registrations_total": 2,
        "confirmed": 0,
        "checked_in": 0,
        "cancelled": 1,
        "waitlist": 1,
        "checkin_rate": 0.0,
    }
    overall = stats_repo.summary(conn)
    assert overall["events"] == 2
    assert overall["published"] == 1
    assert overall["registrations"] == 4
    assert overall["registrations_total"] == 6
    assert overall["confirmed"] == 3
    assert overall["checked_in"] == 1
    assert overall["cancelled"] == 1
    assert overall["waitlist"] == 1
    assert overall["checkin_rate"] == 0.3333
    rich = stats_repo.overview_summary(conn, dataset["event_a"])
    assert rich == {
        "registrations": 4,
        "confirmed": 3,
        "checked_in": 1,
        "pending": 1,
        "cancelled": 0,
        "waitlist": 0,
        "quota": 35,
        "reserved": 4,
        "checkin_rate": 0.3333,
    }


def test_overview_rich_object(
    conn: sqlite3.Connection,
    dataset: dict[str, Any],
) -> None:
    """overview 返回活动、场次、票种、报名明细与指标，且明细与汇总一致。"""
    service = StatsService()
    result = service.overview(_organizer(dataset["owner_id"]), dataset["event_a"])
    assert set(result) == {
        "event",
        "sessions",
        "ticket_types",
        "registrations",
        "summary",
        "trend",
        "by_type",
    }
    event = result["event"]
    assert event["id"] == dataset["event_a"]
    assert event["title"] == "统计测试音乐节"
    assert event["type"] == "音乐"
    assert event["city"] == "上海"
    assert event["venue"] == "新天地"
    assert event["status"] == "PUBLISHED"
    assert event["start_at"] == "2026-12-20T11:00:00Z"
    assert event["end_at"] == "2026-12-20T17:00:00Z"
    assert event["cover"] == "#ff8800"
    assert event["version"] == 0

    assert result["summary"] == {
        "registrations": 4,
        "confirmed": 3,
        "checked_in": 1,
        "pending": 1,
        "cancelled": 0,
        "waitlist": 0,
        "quota": 35,
        "reserved": 4,
        "checkin_rate": 0.3333,
    }

    sessions = result["sessions"]
    assert [session["id"] for session in sessions] == [
        dataset["session_1"],
        dataset["session_2"],
    ]
    assert sessions[0]["name"] == "晚场"
    assert sessions[0]["signup_deadline"] == "2026-12-19T00:00:00Z"
    assert sessions[0]["checkin_start"] == "2026-12-20T10:00:00Z"
    assert sessions[0]["checkin_end"] == "2026-12-20T11:30:00Z"
    assert [item["id"] for item in sessions[0]["ticket_types"]] == [
        dataset["type_1"],
        dataset["type_2"],
    ]
    first_type = sessions[0]["ticket_types"][0]
    assert {
        key: first_type[key]
        for key in ("id", "name", "price_cents", "quota", "reserved", "available")
    } == {
        "id": dataset["type_1"],
        "name": "普通票",
        "price_cents": 6800,
        "quota": 10,
        "reserved": 1,
        "available": 9,
    }
    assert first_type["registered"] == 1
    assert first_type["confirmed"] == 0
    assert first_type["checked_in"] == 0
    assert sessions[0]["quota"] == 15
    assert sessions[0]["confirmed"] == 1
    assert [item["id"] for item in sessions[1]["ticket_types"]] == [dataset["type_3"]]

    flat_types = result["ticket_types"]
    assert len(flat_types) == 3
    assert flat_types[0]["session_id"] == dataset["session_1"]
    assert flat_types[0]["session_name"] == "晚场"
    assert flat_types[2]["session_id"] == dataset["session_2"]
    assert flat_types[2]["available"] == 18

    details = result["registrations"]
    assert len(details) == 4
    assert set(details[0]) == {
        "id",
        "display_name",
        "phone",
        "status",
        "ticket_type_name",
        "session_name",
        "ticket_no",
        "created_at",
        "confirmed_at",
        "checked_at",
    }
    by_id = {item["id"]: item for item in details}
    checked = by_id[dataset["registration_3"]]
    assert checked["display_name"] == "王五"
    assert checked["phone"] == "13900000003"
    assert checked["status"] == "CHECKED_IN"
    assert checked["ticket_type_name"] == "学生票"
    assert checked["session_name"] == "下午场"
    assert checked["ticket_no"] == "TK-0003"
    assert checked["checked_at"] is not None
    assert by_id[dataset["registration_1"]]["ticket_no"] is None
    assert by_id[dataset["registration_1"]]["checked_at"] is None
    assert details[0]["id"] in {
        dataset["registration_4"],
        dataset["registration_3"],
    }

    statuses = [item["status"] for item in details]
    assert result["summary"]["registrations"] == len(details)
    assert result["summary"]["confirmed"] == sum(
        status in {"CONFIRMED", "CHECKED_IN", "NO_SHOW"} for status in statuses
    )
    assert result["summary"]["pending"] == statuses.count("PENDING")
    assert result["summary"]["cancelled"] == statuses.count("CANCELLED")

    assert result["by_type"] == [{"type": "音乐", "events": 1, "registrations": 4}]
    assert len(result["trend"]) == 14


def test_overview_admin_global(
    conn: sqlite3.Connection,
    dataset: dict[str, Any],
) -> None:
    """ADMIN 不传活动时返回全平台指标，活动相关字段为空。"""
    result = StatsService().overview(_admin())
    assert result["event"] is None
    assert result["sessions"] == []
    assert result["ticket_types"] == []
    assert result["registrations"] == []
    assert result["summary"]["registrations"] == 6
    assert result["summary"]["cancelled"] == 1
    assert result["summary"]["waitlist"] == 1
    assert result["summary"]["quota"] == 43
    assert result["summary"]["reserved"] == 4
    assert len(result["trend"]) == 14
    by_type = {item["type"]: item for item in result["by_type"]}
    assert by_type["音乐"] == {"type": "音乐", "events": 1, "registrations": 4}
    assert by_type["展览"] == {"type": "展览", "events": 1, "registrations": 0}


def test_overview_event_filter_and_not_found(
    conn: sqlite3.Connection,
    dataset: dict[str, Any],
) -> None:
    """ADMIN 可按活动过滤；活动不存在时抛 NotFoundError；组织者越权 403。"""
    service = StatsService()
    result = service.overview(_admin(), dataset["event_b"])
    assert result["event"]["id"] == dataset["event_b"]
    assert result["summary"]["registrations"] == 2
    assert result["summary"]["registrations"] == len(result["registrations"])
    assert result["summary"]["cancelled"] == 1
    assert len(result["registrations"]) == 2

    with pytest.raises(NotFoundError, match="活动不存在"):
        service.overview(_admin(), 99999)
    with pytest.raises(ForbiddenError, match="无权查看该活动的统计"):
        service.overview(_organizer(dataset["owner_id"]), dataset["event_b"])


def test_organizer_requires_own_event(dataset: dict[str, Any]) -> None:
    """组织者必须传本人活动；缺省或他人活动分别抛 ValidationError/ForbiddenError。"""
    service = StatsService()
    organizer = _organizer(dataset["owner_id"])
    with pytest.raises(ValidationError, match="请先选择活动"):
        service.overview(organizer)
    with pytest.raises(ValidationError, match="请先选择活动"):
        service.trend(organizer)
    with pytest.raises(ValidationError, match="请先选择活动"):
        service.by_type(organizer)
    with pytest.raises(ForbiddenError, match="无权查看该活动的统计"):
        service.trend(organizer, 14, dataset["event_b"])
    with pytest.raises(ForbiddenError, match="无权查看该活动的统计"):
        service.by_type(organizer, dataset["event_b"])
    with pytest.raises(ForbiddenError, match="无权查看该活动的统计"):
        service.by_session(organizer, dataset["event_b"])
    own = service.trend(organizer, 3, dataset["event_a"])
    assert len(own) == 3


def test_by_type_and_by_session(
    conn: sqlite3.Connection,
    dataset: dict[str, Any],
) -> None:
    """按类型与按场次聚合的数值正确。"""
    service = StatsService()
    organizer = _organizer(dataset["owner_id"])
    types = service.by_type(organizer, dataset["event_a"])
    assert types == [{"type": "音乐", "events": 1, "registrations": 4}]
    assert service.by_type(_admin()) == [
        {"type": "展览", "events": 1, "registrations": 0},
        {"type": "音乐", "events": 1, "registrations": 4},
    ]

    sessions = service.by_session(organizer, dataset["event_a"])
    assert len(sessions) == 2
    first, second = sessions
    assert first["session_id"] == dataset["session_1"]
    assert first["quota"] == 15
    assert first["reserved"] == 2
    assert first["confirmed"] == 1
    assert first["checked_in"] == 0
    assert second["session_id"] == dataset["session_2"]
    assert second["quota"] == 20
    assert second["reserved"] == 2
    assert second["confirmed"] == 2
    assert second["checked_in"] == 1


def test_trend_pads_missing_days(
    conn: sqlite3.Connection,
    dataset: dict[str, Any],
) -> None:
    """趋势只取最近 days 天，缺失日期补 0，且按活动过滤。"""
    service = StatsService()
    today = utc_now().date()
    rows = service.trend(_admin(), 3, dataset["event_a"])
    assert len(rows) == 3
    assert [row["date"] for row in rows] == [
        (today - timedelta(days=2)).isoformat(),
        (today - timedelta(days=1)).isoformat(),
        today.isoformat(),
    ]
    assert [row["count"] for row in rows] == [0, 1, 1]

    overall = service.trend(_admin(), 3)
    assert [row["count"] for row in overall] == [0, 1, 3]


@pytest.mark.parametrize("days", [0, 367, True, 2.5, "3", None])
def test_trend_rejects_invalid_days(dataset: dict[str, Any], days: Any) -> None:
    """天数非法时抛 ValidationError。"""
    with pytest.raises(ValidationError, match="统计天数"):
        StatsService().trend(_admin(), days, dataset["event_a"])


def test_permission_and_auth(dataset: dict[str, Any]) -> None:
    """参与者无统计权限，未登录抛 AuthError。"""
    participant = CurrentUser(id=dataset["owner_id"], display_name="观众", roles=["PARTICIPANT"])
    with pytest.raises(ForbiddenError, match="需要以下角色之一"):
        StatsService().overview(participant, dataset["event_a"])
    with pytest.raises(AuthError):
        StatsService().overview(None, dataset["event_a"])


def test_empty_event_summary(conn: sqlite3.Connection) -> None:
    """空活动所有指标为 0，趋势补齐 14 天，活动无场次时起止为空。"""
    owner = _user(conn, "empty-owner", "空活动组织者")
    event = events.insert(
        conn,
        owner,
        {
            "title": "空活动",
            "type": "讲座",
            "city": "杭州",
            "venue": "报告厅",
            "status": "DRAFT",
        },
    )
    event_id = int(event["id"])
    result = StatsService().overview(_organizer(owner), event_id)
    assert result["summary"] == {
        "registrations": 0,
        "confirmed": 0,
        "checked_in": 0,
        "pending": 0,
        "cancelled": 0,
        "waitlist": 0,
        "quota": 0,
        "reserved": 0,
        "checkin_rate": 0.0,
    }
    assert result["event"]["start_at"] is None
    assert result["event"]["end_at"] is None
    assert result["sessions"] == []
    assert result["ticket_types"] == []
    assert result["registrations"] == []
    assert len(result["trend"]) == 14
    assert all(row["count"] == 0 for row in result["trend"])
