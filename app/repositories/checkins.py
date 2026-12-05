"""核验记录数据访问。"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence
from typing import Any

from app.clock import iso_now

_COLUMNS = (
    "id, ticket_id, registration_id, operator_id, session_id, checked_at, result, note"
)


def insert(conn: sqlite3.Connection, data: Mapping[str, Any]) -> sqlite3.Row:
    """插入核验记录并返回新行。"""
    payload = {
        "ticket_id": data["ticket_id"],
        "registration_id": data["registration_id"],
        "operator_id": data["operator_id"],
        "session_id": data["session_id"],
        "checked_at": data.get("checked_at", iso_now()),
        "result": data["result"],
        "note": data.get("note"),
    }
    cursor = conn.execute(
        """
        INSERT INTO checkins (
            ticket_id, registration_id, operator_id, session_id, checked_at, result, note
        ) VALUES (
            :ticket_id, :registration_id, :operator_id, :session_id, :checked_at,
            :result, :note
        )
        """,
        payload,
    )
    row = conn.execute(
        f"SELECT {_COLUMNS} FROM checkins WHERE id = ?",
        (int(cursor.lastrowid),),
    ).fetchone()
    if row is None:
        raise RuntimeError("核验记录创建后未能读取记录")
    return row


def get_by_ticket(conn: sqlite3.Connection, ticket_id: int) -> sqlite3.Row | None:
    """按票券查询核验记录。"""
    return conn.execute(
        f"SELECT {_COLUMNS} FROM checkins WHERE ticket_id = ?",
        (ticket_id,),
    ).fetchone()


def list_recent(
    conn: sqlite3.Connection,
    session_ids: Sequence[int],
    limit: int = 20,
) -> list[sqlite3.Row]:
    """列出指定场次最近的核验记录。"""
    ordered_ids = list(session_ids)
    if not ordered_ids:
        return []
    placeholders = ", ".join("?" for _ in ordered_ids)
    return conn.execute(
        "SELECT c.*, t.ticket_no, u.display_name AS operator_name "
        "FROM checkins c "
        "JOIN tickets t ON t.id = c.ticket_id "
        "JOIN users u ON u.id = c.operator_id "
        f"WHERE c.session_id IN ({placeholders}) "
        "ORDER BY c.checked_at DESC, c.id DESC LIMIT ?",
        (*ordered_ids, limit),
    ).fetchall()


def count_for_event(conn: sqlite3.Connection, event_id: int) -> int:
    """统计活动的核验记录数。"""
    row = conn.execute(
        "SELECT COUNT(*) AS total FROM checkins c "
        "JOIN sessions s ON s.id = c.session_id WHERE s.event_id = ?",
        (event_id,),
    ).fetchone()
    return int(row["total"]) if row is not None else 0
