"""候补队列数据访问。"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from typing import Any

from app.clock import iso_now

_COLUMNS = (
    "id, user_id, event_id, session_id, ticket_type_id, status, joined_at, "
    "promoted_registration_id, cancelled_at"
)
_WRITABLE = frozenset({"promoted_registration_id", "cancelled_at"})


def insert(conn: sqlite3.Connection, data: Mapping[str, Any]) -> sqlite3.Row:
    """插入候补记录并返回新行。"""
    payload = {
        "user_id": data["user_id"],
        "event_id": data["event_id"],
        "session_id": data["session_id"],
        "ticket_type_id": data["ticket_type_id"],
        "status": data.get("status", "WAITING"),
        "joined_at": data.get("joined_at", iso_now()),
    }
    cursor = conn.execute(
        """
        INSERT INTO waitlist (
            user_id, event_id, session_id, ticket_type_id, status, joined_at
        ) VALUES (
            :user_id, :event_id, :session_id, :ticket_type_id, :status, :joined_at
        )
        """,
        payload,
    )
    row = get(conn, int(cursor.lastrowid))
    if row is None:
        raise RuntimeError("候补记录创建后未能读取记录")
    return row


def get(conn: sqlite3.Connection, entry_id: int) -> sqlite3.Row | None:
    """按主键查询候补记录。"""
    return conn.execute(
        f"SELECT {_COLUMNS} FROM waitlist WHERE id = ?",
        (entry_id,),
    ).fetchone()


def find_waiting(
    conn: sqlite3.Connection,
    user_id: int,
    ticket_type_id: int,
) -> sqlite3.Row | None:
    """查询用户在某票种上的排队中记录。"""
    return conn.execute(
        f"SELECT {_COLUMNS} FROM waitlist "
        "WHERE user_id = ? AND ticket_type_id = ? AND status = 'WAITING'",
        (user_id, ticket_type_id),
    ).fetchone()


def head_waiting(
    conn: sqlite3.Connection,
    ticket_type_id: int,
) -> sqlite3.Row | None:
    """返回票种候补队列的队首。"""
    return conn.execute(
        f"SELECT {_COLUMNS} FROM waitlist "
        "WHERE ticket_type_id = ? AND status = 'WAITING' "
        "ORDER BY joined_at, id LIMIT 1",
        (ticket_type_id,),
    ).fetchone()


def mark(
    conn: sqlite3.Connection,
    entry_id: int,
    status: str,
    **fields: Any,
) -> bool:
    """更新候补记录状态及附加字段,返回是否命中。"""
    unknown = set(fields) - _WRITABLE
    if unknown:
        raise ValueError(f"不支持的候补字段: {sorted(unknown)}")
    parts = ["status = :status"]
    params: dict[str, Any] = {"status": status, "entry_id": entry_id}
    for name, value in fields.items():
        parts.append(f"{name} = :{name}")
        params[name] = value
    cursor = conn.execute(
        f"UPDATE waitlist SET {', '.join(parts)} WHERE id = :entry_id",
        params,
    )
    return cursor.rowcount == 1


def list_mine(
    conn: sqlite3.Connection,
    user_id: int,
    limit: int | None = None,
) -> list[sqlite3.Row]:
    """列出用户的候补记录,附带活动与场次展示字段。"""
    sql = (
        "SELECT w.*, e.title AS event_title, e.city AS event_city, "
        "s.name AS session_name, s.start_time AS session_start_time, "
        "tt.name AS ticket_type_name "
        "FROM waitlist w "
        "JOIN events e ON e.id = w.event_id "
        "JOIN sessions s ON s.id = w.session_id "
        "JOIN ticket_types tt ON tt.id = w.ticket_type_id "
        "WHERE w.user_id = ? ORDER BY w.joined_at DESC, w.id DESC"
    )
    params: list[Any] = [user_id]
    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)
    return conn.execute(sql, params).fetchall()


def count_waiting(conn: sqlite3.Connection, ticket_type_id: int) -> int:
    """统计票种当前排队人数。"""
    row = conn.execute(
        "SELECT COUNT(*) AS total FROM waitlist "
        "WHERE ticket_type_id = ? AND status = 'WAITING'",
        (ticket_type_id,),
    ).fetchone()
    return int(row["total"]) if row is not None else 0
