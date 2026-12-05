"""票券数据访问。"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from typing import Any

from app.clock import iso_now

_COLUMNS = "id, registration_id, ticket_no, qr_token, status, issued_at"


def insert(conn: sqlite3.Connection, data: Mapping[str, Any]) -> sqlite3.Row:
    """插入票券并返回新行。"""
    payload = {
        "registration_id": data["registration_id"],
        "ticket_no": data["ticket_no"],
        "qr_token": data["qr_token"],
        "status": data.get("status", "VALID"),
        "issued_at": data.get("issued_at", iso_now()),
    }
    cursor = conn.execute(
        """
        INSERT INTO tickets (registration_id, ticket_no, qr_token, status, issued_at)
        VALUES (
            :registration_id, :ticket_no, :qr_token, :status, :issued_at
        )
        """,
        payload,
    )
    row = get(conn, int(cursor.lastrowid))
    if row is None:
        raise RuntimeError("票券创建后未能读取记录")
    return row


def get(conn: sqlite3.Connection, ticket_id: int) -> sqlite3.Row | None:
    """按主键查询票券。"""
    return conn.execute(
        f"SELECT {_COLUMNS} FROM tickets WHERE id = ?",
        (ticket_id,),
    ).fetchone()


def get_by_no(conn: sqlite3.Connection, ticket_no: str) -> sqlite3.Row | None:
    """按票号查询票券。"""
    return conn.execute(
        f"SELECT {_COLUMNS} FROM tickets WHERE ticket_no = ?",
        (ticket_no,),
    ).fetchone()


def get_by_qr_token(conn: sqlite3.Connection, qr_token: str) -> sqlite3.Row | None:
    """按二维码令牌查询票券。"""
    return conn.execute(
        f"SELECT {_COLUMNS} FROM tickets WHERE qr_token = ?",
        (qr_token,),
    ).fetchone()


def get_by_registration(
    conn: sqlite3.Connection,
    registration_id: int,
) -> sqlite3.Row | None:
    """按报名查询票券。"""
    return conn.execute(
        f"SELECT {_COLUMNS} FROM tickets WHERE registration_id = ?",
        (registration_id,),
    ).fetchone()


def list_by_user(conn: sqlite3.Connection, user_id: int) -> list[sqlite3.Row]:
    """列出用户的票券,附带报名与活动展示字段。"""
    return conn.execute(
        "SELECT t.*, r.status AS registration_status, r.session_id, "
        "s.name AS session_name, s.start_time AS session_start_time, "
        "e.id AS event_id, e.title AS event_title, e.venue AS event_venue "
        "FROM tickets t "
        "JOIN registrations r ON r.id = t.registration_id "
        "JOIN sessions s ON s.id = r.session_id "
        "JOIN events e ON e.id = r.event_id "
        "WHERE r.user_id = ? ORDER BY t.issued_at DESC, t.id DESC",
        (user_id,),
    ).fetchall()


def exists_no(conn: sqlite3.Connection, ticket_no: str) -> bool:
    """判断票号是否已存在。"""
    row = conn.execute(
        "SELECT 1 FROM tickets WHERE ticket_no = ? LIMIT 1",
        (ticket_no,),
    ).fetchone()
    return row is not None


def exists_qr_token(conn: sqlite3.Connection, qr_token: str) -> bool:
    """判断二维码令牌是否已存在。"""
    row = conn.execute(
        "SELECT 1 FROM tickets WHERE qr_token = ? LIMIT 1",
        (qr_token,),
    ).fetchone()
    return row is not None


def update_status(
    conn: sqlite3.Connection,
    ticket_id: int,
    from_status: str,
    to_status: str,
) -> bool:
    """条件更新票状态(状态机迁移),成功返回 True。"""
    cursor = conn.execute(
        "UPDATE tickets SET status = ? WHERE id = ? AND status = ?",
        (to_status, ticket_id, from_status),
    )
    return cursor.rowcount == 1
