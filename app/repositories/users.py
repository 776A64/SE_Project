"""用户与角色数据访问。"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from typing import Any

from app.clock import iso_now
from app.errors import NotFoundError

_COLUMNS = "id, username, password_hash, display_name, phone, created_at"


def get(conn: sqlite3.Connection, user_id: int) -> sqlite3.Row | None:
    """按主键查询用户。"""
    return conn.execute(
        f"SELECT {_COLUMNS} FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()


def get_by_username(conn: sqlite3.Connection, username: str) -> sqlite3.Row | None:
    """按用户名查询用户。"""
    return conn.execute(
        f"SELECT {_COLUMNS} FROM users WHERE username = ?",
        (username,),
    ).fetchone()


def create(
    conn: sqlite3.Connection,
    username: str,
    password_hash: str,
    display_name: str,
    *,
    phone: str | None = None,
    created_at: str | None = None,
) -> sqlite3.Row:
    """创建用户并返回新行。"""
    cursor = conn.execute(
        """
        INSERT INTO users (username, password_hash, display_name, phone, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (username, password_hash, display_name, phone, created_at or iso_now()),
    )
    row = get(conn, int(cursor.lastrowid))
    if row is None:
        raise RuntimeError("用户创建后未能读取记录")
    return row


def list_all(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """按主键升序列出全部用户。"""
    return conn.execute(f"SELECT {_COLUMNS} FROM users ORDER BY id").fetchall()


def get_role_by_code(conn: sqlite3.Connection, code: str) -> sqlite3.Row | None:
    """按角色编码查询角色。"""
    return conn.execute(
        "SELECT id, code, name FROM roles WHERE code = ?",
        (code,),
    ).fetchone()


def list_roles(conn: sqlite3.Connection, user_id: int) -> list[str]:
    """返回用户的角色编码列表(按编码排序)。"""
    rows = conn.execute(
        """
        SELECT r.code FROM roles r
        JOIN user_roles ur ON ur.role_id = r.id
        WHERE ur.user_id = ?
        ORDER BY r.code
        """,
        (user_id,),
    ).fetchall()
    return [str(row["code"]) for row in rows]


def add_role(conn: sqlite3.Connection, user_id: int, code: str) -> None:
    """为用户授予角色,重复授予时忽略。"""
    role = get_role_by_code(conn, code)
    if role is None:
        raise NotFoundError(f"角色不存在: {code}")
    conn.execute(
        "INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?, ?)",
        (user_id, role["id"]),
    )


def update_profile(
    conn: sqlite3.Connection,
    user_id: int,
    fields: Mapping[str, Any],
) -> sqlite3.Row:
    """更新用户可编辑资料(display_name/phone/password_hash)。"""
    allowed = {"display_name", "phone", "password_hash"}
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"不支持的用户字段: {sorted(unknown)}")
    if fields:
        assignments = ", ".join(f"{name} = :{name}" for name in fields)
        params = dict(fields)
        params["user_id"] = user_id
        conn.execute(f"UPDATE users SET {assignments} WHERE id = :user_id", params)
    row = get(conn, user_id)
    if row is None:
        raise NotFoundError("用户不存在")
    return row
