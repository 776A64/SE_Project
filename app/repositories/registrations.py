"""报名数据访问。"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from typing import Any

from app.clock import iso_now

_COLUMNS = (
    "id, user_id, event_id, session_id, ticket_type_id, status, idempotency_key, "
    "created_at, expires_at, confirmed_at, cancelled_at, cancel_reason, version"
)
ACTIVE_STATUSES = ("PENDING", "CONFIRMED", "CHECKED_IN")
OCCUPIED_STATUSES = ("PENDING", "CONFIRMED", "CHECKED_IN", "NO_SHOW")
_WRITABLE = frozenset(
    {"status", "expires_at", "confirmed_at", "cancelled_at", "cancel_reason"}
)


def _select() -> str:
    """返回报名基础查询语句。"""
    return f"SELECT {_COLUMNS} FROM registrations"


def insert(conn: sqlite3.Connection, data: Mapping[str, Any]) -> sqlite3.Row:
    """插入报名并返回新行。"""
    payload = {
        "user_id": data["user_id"],
        "event_id": data["event_id"],
        "session_id": data["session_id"],
        "ticket_type_id": data["ticket_type_id"],
        "status": data.get("status", "PENDING"),
        "idempotency_key": data.get("idempotency_key"),
        "created_at": data.get("created_at", iso_now()),
        "expires_at": data.get("expires_at"),
    }
    cursor = conn.execute(
        """
        INSERT INTO registrations (
            user_id, event_id, session_id, ticket_type_id, status,
            idempotency_key, created_at, expires_at
        ) VALUES (
            :user_id, :event_id, :session_id, :ticket_type_id, :status,
            :idempotency_key, :created_at, :expires_at
        )
        """,
        payload,
    )
    row = get(conn, int(cursor.lastrowid))
    if row is None:
        raise RuntimeError("报名创建后未能读取记录")
    return row


def get(conn: sqlite3.Connection, registration_id: int) -> sqlite3.Row | None:
    """按主键查询报名。"""
    return conn.execute(f"{_select()} WHERE id = ?", (registration_id,)).fetchone()


def get_for_update(conn: sqlite3.Connection, registration_id: int) -> sqlite3.Row | None:
    """在事务中读取报名;写锁由外层 BEGIN IMMEDIATE 持有。"""
    return get(conn, registration_id)


def find_active(
    conn: sqlite3.Connection,
    user_id: int,
    session_id: int,
) -> sqlite3.Row | None:
    """查询用户在同一场次的有效报名。"""
    placeholders = ", ".join("?" for _ in ACTIVE_STATUSES)
    return conn.execute(
        f"{_select()} WHERE user_id = ? AND session_id = ? AND status IN ({placeholders}) "
        "ORDER BY id LIMIT 1",
        (user_id, session_id, *ACTIVE_STATUSES),
    ).fetchone()


def find_by_idempotency(
    conn: sqlite3.Connection,
    idempotency_key: str,
) -> sqlite3.Row | None:
    """按幂等键查询报名。"""
    return conn.execute(
        f"{_select()} WHERE idempotency_key = ?",
        (idempotency_key,),
    ).fetchone()


def update_status(
    conn: sqlite3.Connection,
    registration_id: int,
    from_status: str,
    to_status: str,
    **fields: Any,
) -> bool:
    """以当前状态为条件更新报名状态,返回是否命中。"""
    unknown = set(fields) - (_WRITABLE - {"status"})
    if unknown:
        raise ValueError(f"不支持的报名字段: {sorted(unknown)}")
    params: dict[str, Any] = {"status": to_status, "registration_id": registration_id}
    params["from_status"] = from_status
    parts = ["status = :status", "version = version + 1"]
    for name, value in fields.items():
        parts.append(f"{name} = :{name}")
        params[name] = value
    cursor = conn.execute(
        f"UPDATE registrations SET {', '.join(parts)} "
        "WHERE id = :registration_id AND status = :from_status",
        params,
    )
    return cursor.rowcount == 1


def list_mine(
    conn: sqlite3.Connection,
    user_id: int,
    limit: int | None = None,
) -> list[sqlite3.Row]:
    """列出用户的报名记录,附带活动与场次展示字段。"""
    sql = (
        "SELECT r.*, e.title AS event_title, e.city AS event_city, "
        "e.cover_color AS event_cover_color, s.name AS session_name, "
        "s.start_time AS session_start_time, s.end_time AS session_end_time, "
        "tt.name AS ticket_type_name "
        "FROM registrations r "
        "JOIN events e ON e.id = r.event_id "
        "JOIN sessions s ON s.id = r.session_id "
        "JOIN ticket_types tt ON tt.id = r.ticket_type_id "
        "WHERE r.user_id = ? ORDER BY r.created_at DESC, r.id DESC"
    )
    params: list[Any] = [user_id]
    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)
    return conn.execute(sql, params).fetchall()


def count_occupied(conn: sqlite3.Connection, ticket_type_id: int) -> int:
    """统计票种当前占用的名额(含未释放的 NO_SHOW)。"""
    placeholders = ", ".join("?" for _ in OCCUPIED_STATUSES)
    row = conn.execute(
        f"SELECT COUNT(*) AS total FROM registrations "
        f"WHERE ticket_type_id = ? AND status IN ({placeholders})",
        (ticket_type_id, *OCCUPIED_STATUSES),
    ).fetchone()
    return int(row["total"]) if row is not None else 0


def list_expired_candidates(
    conn: sqlite3.Connection,
    now_iso: str,
    limit: int,
) -> list[sqlite3.Row]:
    """列出已到期仍处于待支付的报名。"""
    return conn.execute(
        f"{_select()} WHERE status = 'PENDING' AND expires_at IS NOT NULL "
        "AND expires_at <= ? ORDER BY expires_at, id LIMIT ?",
        (now_iso, limit),
    ).fetchall()


def list_for_session(
    conn: sqlite3.Connection,
    session_id: int,
    status: str | None = None,
) -> list[sqlite3.Row]:
    """列出场次的报名,可按状态过滤。"""
    sql = f"{_select()} WHERE session_id = ?"
    params: list[Any] = [session_id]
    if status is not None:
        sql += " AND status = ?"
        params.append(status)
    sql += " ORDER BY created_at, id"
    return conn.execute(sql, params).fetchall()


def list_for_event(
    conn: sqlite3.Connection,
    event_id: int,
    status: str | None = None,
) -> list[sqlite3.Row]:
    """列出活动的报名,可按状态过滤。"""
    sql = f"{_select()} WHERE event_id = ?"
    params: list[Any] = [event_id]
    if status is not None:
        sql += " AND status = ?"
        params.append(status)
    sql += " ORDER BY created_at, id"
    return conn.execute(sql, params).fetchall()
