"""名单导出服务的测试。"""

from __future__ import annotations

import re
import sqlite3
from typing import Any

import pytest
from flask import Flask

from app.clock import to_iso, utc_now
from app.errors import AuthError, ForbiddenError, NotFoundError, ValidationError
from app.models import CurrentUser
from app.repositories import events, registrations, tickets, users
from app.services.export_service import CSV_HEADERS, ExportService, _escape_cell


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
    """构造两个活动与四条报名，覆盖中文、逗号、引号和公式前缀。"""
    owner = _user(conn, "csv-owner", "导出组织者", "13800000001")
    other = _user(conn, "csv-other", "其他组织者", "13800000002")
    buyer_1 = _user(conn, "csv-buyer1", "=SUM(A1)", "+8613800138000")
    buyer_2 = _user(conn, "csv-buyer2", '张"三', None)
    buyer_3 = _user(conn, "csv-buyer3", "@李四", "13800000003")
    buyer_4 = _user(conn, "csv-buyer4", "王五", "13800000004")
    now = utc_now().replace(microsecond=0)

    event_a = events.insert(
        conn,
        owner,
        {
            "title": "音乐,之夜",
            "type": "音乐",
            "city": "上海",
            "venue": "新天地",
            "status": "PUBLISHED",
        },
    )
    event_b = events.insert(
        conn,
        other,
        {
            "title": "导出过滤展览",
            "type": "展览",
            "city": "上海",
            "venue": "西岸",
            "status": "DRAFT",
        },
    )
    session_a = events.insert_session(
        conn,
        int(event_a["id"]),
        {
            "name": '"VIP"场',
            "start_time": "2026-12-05T10:00:00Z",
            "end_time": "2026-12-05T12:00:00Z",
            "checkin_start": "2026-12-05T09:00:00Z",
            "checkin_end": "2026-12-05T10:30:00Z",
            "signup_deadline": "2026-12-04T00:00:00Z",
        },
    )
    session_b = events.insert_session(
        conn,
        int(event_b["id"]),
        {
            "name": "普通场",
            "start_time": "2026-12-06T10:00:00Z",
            "end_time": "2026-12-06T12:00:00Z",
            "checkin_start": "2026-12-06T09:00:00Z",
            "checkin_end": "2026-12-06T10:30:00Z",
            "signup_deadline": "2026-12-05T00:00:00Z",
        },
    )
    type_a = events.insert_ticket_type(conn, int(session_a["id"]), "VIP,票", 6800, 10)
    type_b = events.insert_ticket_type(conn, int(session_b["id"]), "展览票", 5000, 10)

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
                "idempotency_key": f"csv-idem-{index}",
                "created_at": created_at,
            },
        )
        return int(row["id"])

    registration_1 = add_registration(
        1, buyer_1, int(event_a["id"]), int(session_a["id"]), int(type_a["id"]),
        "CHECKED_IN", "2026-12-05T02:15:00Z",
    )
    registration_2 = add_registration(
        2, buyer_2, int(event_a["id"]), int(session_a["id"]), int(type_a["id"]),
        "CONFIRMED", "2026-12-04T23:00:00Z",
    )
    registration_3 = add_registration(
        3, buyer_3, int(event_a["id"]), int(session_a["id"]), int(type_a["id"]),
        "CANCELLED", "2026-12-03T01:00:00Z",
    )
    add_registration(
        4, buyer_4, int(event_b["id"]), int(session_b["id"]), int(type_b["id"]),
        "CONFIRMED", to_iso(now),
    )
    conn.execute(
        "UPDATE registrations SET confirmed_at = ? WHERE id IN (?, ?)",
        ("2026-12-05T02:16:00Z", registration_1, registration_2),
    )
    conn.execute(
        "UPDATE registrations SET cancelled_at = ? WHERE id = ?",
        ("2026-12-03T02:00:00Z", registration_3),
    )
    ticket_1 = tickets.insert(
        conn,
        {
            "registration_id": registration_1,
            "ticket_no": "TK-0001",
            "qr_token": "qr-csv-0001",
        },
    )
    conn.execute(
        "INSERT INTO checkins (ticket_id, registration_id, operator_id, session_id, "
        "checked_at, result) VALUES (?, ?, ?, ?, ?, 'OK')",
        (
            int(ticket_1["id"]),
            registration_1,
            owner,
            int(session_a["id"]),
            "2026-12-05T02:20:00Z",
        ),
    )
    return {
        "owner_id": owner,
        "other_id": other,
        "event_a": int(event_a["id"]),
        "event_b": int(event_b["id"]),
        "registration_1": registration_1,
        "registration_2": registration_2,
        "registration_3": registration_3,
    }


@pytest.fixture()
def dataset(conn: sqlite3.Connection) -> dict[str, Any]:
    """公共数据集。"""
    return _seed(conn)


def _organizer(owner_id: int) -> CurrentUser:
    return CurrentUser(id=owner_id, display_name="导出组织者", roles=["ORGANIZER"])


def _admin() -> CurrentUser:
    return CurrentUser(id=999, display_name="平台管理员", roles=["ADMIN"])


def _split(csv_text: str) -> list[str]:
    return csv_text.lstrip("\ufeff").split("\r\n")


def test_csv_content(dataset: dict[str, Any]) -> None:
    """CSV 带 BOM、中文表头、CRLF、正确行数与字段转义。"""
    filename, csv_text, row_count = ExportService().registrations_csv(
        _organizer(dataset["owner_id"]),
        dataset["event_a"],
    )
    assert row_count == 3
    assert re.fullmatch(r"registrations-\d{8}-\d{6}\.csv", filename)
    assert csv_text.startswith("\ufeff")
    assert "\r\n" in csv_text
    assert "\n" not in csv_text.replace("\r\n", "")

    lines = _split(csv_text)
    assert lines[0] == ",".join(CSV_HEADERS)
    assert len(lines) == 5
    assert lines[-1] == ""
    body = "\r\n".join(lines[1:4])
    assert '"音乐,之夜"' in body
    assert '"VIP,票"' in body
    assert '"""VIP""场"' in body
    assert '"张""三"' in body
    assert "'=SUM(A1)" in body
    assert "'+8613800138000" in body
    assert "@李四" in body
    assert "已核验" in body
    assert "已确认" in body
    assert "已取消" in body
    assert "68.00" in body
    assert "2026-12-05 10:15:00" in body
    assert "2026-12-05 10:16:00" in body
    assert "2026-12-05 10:20:00" in body
    assert "TK-0001" in body
    assert "导出过滤展览" not in csv_text
    assert csv_text.encode("utf-8").decode("utf-8") == csv_text
    assert "报名号" in csv_text


def test_csv_row_order_and_missing_ticket(dataset: dict[str, Any]) -> None:
    """报名明细按报名时间倒序，无票号/核验时间时输出空列。"""
    _, csv_text, _ = ExportService().registrations_csv(
        _organizer(dataset["owner_id"]),
        dataset["event_a"],
    )
    lines = _split(csv_text)[1:4]
    ids = [line.split(",", 1)[0] for line in lines]
    assert ids == [
        str(dataset["registration_1"]),
        str(dataset["registration_2"]),
        str(dataset["registration_3"]),
    ]
    second = lines[1]
    assert "TK-0001" not in second


def test_csv_event_filter(dataset: dict[str, Any]) -> None:
    """ADMIN 可按活动过滤，也可导出全平台。"""
    service = ExportService()
    _, csv_a, count_a = service.registrations_csv(_admin(), dataset["event_a"])
    assert count_a == 3
    _, csv_b, count_b = service.registrations_csv(_admin(), dataset["event_b"])
    assert count_b == 1
    assert "导出过滤展览" in csv_b
    assert "音乐,之夜" not in csv_b
    _, csv_all, count_all = service.registrations_csv(_admin())
    assert count_all == 4
    assert "导出过滤展览" in csv_all
    assert "音乐,之夜" in csv_all
    assert len(_split(csv_a)) == 5


def test_csv_empty_event(conn: sqlite3.Connection) -> None:
    """空活动只输出 BOM 与表头。"""
    owner = _user(conn, "csv-empty", "空活动组织者")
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
    filename, csv_text, row_count = ExportService().registrations_csv(
        _organizer(owner),
        int(event["id"]),
    )
    assert row_count == 0
    assert re.fullmatch(r"registrations-\d{8}-\d{6}\.csv", filename)
    assert csv_text == "\ufeff" + ",".join(CSV_HEADERS) + "\r\n"
    assert len(_split(csv_text)) == 2


def test_export_permissions(dataset: dict[str, Any]) -> None:
    """组织者只能导出本人活动；管理员可全平台；无权限与未登录被拒。"""
    service = ExportService()
    organizer = _organizer(dataset["owner_id"])
    _, _, count = service.registrations_csv(organizer, dataset["event_a"])
    assert count == 3
    with pytest.raises(ValidationError, match="请先选择活动"):
        service.registrations_csv(organizer)
    with pytest.raises(ForbiddenError, match="无权导出该活动的名单"):
        service.registrations_csv(organizer, dataset["event_b"])
    with pytest.raises(NotFoundError, match="活动不存在"):
        service.registrations_csv(_admin(), 99999)

    participant = CurrentUser(id=dataset["owner_id"], display_name="观众", roles=["PARTICIPANT"])
    with pytest.raises(ForbiddenError, match="需要以下角色之一"):
        service.registrations_csv(participant, dataset["event_a"])
    with pytest.raises(AuthError):
        service.registrations_csv(None, dataset["event_a"])


@pytest.mark.parametrize(
    "raw",
    ["=SUM(A1)", "+1", "-1", "@name", "\tvalue", "\rvalue"],
)
def test_escape_dangerous_prefixes(raw: str) -> None:
    """六类危险前缀都加单引号（字段被引号包裹时检查内层）。"""
    escaped = _escape_cell(raw)
    core = escaped[1:-1] if escaped.startswith('"') else escaped
    assert core.startswith("'")
    assert "'" + raw.replace('"', '""') in escaped
