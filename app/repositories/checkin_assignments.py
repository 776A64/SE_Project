"""检票人员场次分配数据访问。"""

from __future__ import annotations

import sqlite3


def assign(conn: sqlite3.Connection, user_id: int, session_id: int) -> bool:
    """为检票人员分配场次,已存在时返回 False。"""
    cursor = conn.execute(
        "INSERT OR IGNORE INTO checkin_assignments (user_id, session_id) VALUES (?, ?)",
        (user_id, session_id),
    )
    return cursor.rowcount == 1


def unassign(conn: sqlite3.Connection, user_id: int, session_id: int) -> bool:
    """取消检票人员的场次分配,返回是否删除。"""
    cursor = conn.execute(
        "DELETE FROM checkin_assignments WHERE user_id = ? AND session_id = ?",
        (user_id, session_id),
    )
    return cursor.rowcount == 1


def is_assigned(conn: sqlite3.Connection, user_id: int, session_id: int) -> bool:
    """判断检票人员是否被分配到该场次。"""
    row = conn.execute(
        "SELECT 1 FROM checkin_assignments WHERE user_id = ? AND session_id = ?",
        (user_id, session_id),
    ).fetchone()
    return row is not None


def list_session_ids(conn: sqlite3.Connection, user_id: int) -> list[int]:
    """列出检票人员被分配的场次主键。"""
    rows = conn.execute(
        "SELECT session_id FROM checkin_assignments WHERE user_id = ? ORDER BY session_id",
        (user_id,),
    ).fetchall()
    return [int(row["session_id"]) for row in rows]


def list_assignments(conn: sqlite3.Connection, session_id: int) -> list[sqlite3.Row]:
    """列出某场次被分配的检票人员。"""
    return conn.execute(
        "SELECT ca.user_id, ca.session_id, u.display_name "
        "FROM checkin_assignments ca JOIN users u ON u.id = ca.user_id "
        "WHERE ca.session_id = ? ORDER BY ca.user_id",
        (session_id,),
    ).fetchall()
