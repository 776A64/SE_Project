"""活动、场次与票种数据访问。"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from typing import Any

from app.clock import iso_now
from app.errors import NotFoundError, StateConflictError
from app.validators import normalize_page

DEFAULT_PAGE_SIZE = 12
_EVENT_WRITABLE = frozenset(
    {
        "title",
        "type",
        "city",
        "venue",
        "description",
        "cover_color",
        "promo_paid",
        "status",
        "reject_reason",
        "submitted_at",
        "approved_by",
        "approved_at",
    }
)
_SESSION_WRITABLE = frozenset(
    {
        "name",
        "start_time",
        "end_time",
        "checkin_start",
        "checkin_end",
        "signup_deadline",
    }
)
_TICKET_TYPE_WRITABLE = frozenset({"name", "price_cents", "quota"})
_NEXT_START_SQL = (
    "(SELECT MIN(s.start_time) FROM sessions s WHERE s.event_id = e.id)"
)
_MIN_PRICE_SQL = (
    "(SELECT MIN(tt.price_cents) FROM sessions s "
    "JOIN ticket_types tt ON tt.session_id = s.id WHERE s.event_id = e.id)"
)
_LIKE_ESCAPE = " ESCAPE '\\'"
_ORDER_CLAUSES = {
    "recommend": "e.promo_paid DESC, next_start IS NULL, next_start ASC, e.id ASC",
    "time_asc": "next_start IS NULL, next_start ASC, e.id ASC",
    "time_desc": "next_start IS NULL, next_start DESC, e.id DESC",
    "price_asc": "min_price IS NULL, min_price ASC, e.id ASC",
    "price_desc": "min_price IS NULL, min_price DESC, e.id DESC",
    "newest": "e.created_at DESC, e.id DESC",
}
_SESSION_COLUMNS = (
    "id, event_id, name, start_time, end_time, checkin_start, checkin_end, signup_deadline"
)
_TICKET_TYPE_COLUMNS = "id, session_id, name, price_cents, quota, reserved"


def get(conn: sqlite3.Connection, event_id: int) -> sqlite3.Row | None:
    """按主键查询活动。"""
    return conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()


def insert(
    conn: sqlite3.Connection,
    organizer_id: int,
    data: Mapping[str, Any],
) -> sqlite3.Row:
    """插入活动并返回新行。"""
    now = iso_now()
    payload = {
        "organizer_id": organizer_id,
        "title": data["title"],
        "type": data["type"],
        "city": data["city"],
        "venue": data["venue"],
        "description": data.get("description", ""),
        "cover_color": data.get("cover_color", "#1d4ed8"),
        "promo_paid": int(data.get("promo_paid", 0)),
        "status": data.get("status", "DRAFT"),
        "reject_reason": data.get("reject_reason"),
        "created_at": data.get("created_at", now),
        "updated_at": data.get("updated_at", now),
    }
    cursor = conn.execute(
        """
        INSERT INTO events (
            organizer_id, title, type, city, venue, description, cover_color,
            promo_paid, status, reject_reason, created_at, updated_at
        ) VALUES (
            :organizer_id, :title, :type, :city, :venue, :description, :cover_color,
            :promo_paid, :status, :reject_reason, :created_at, :updated_at
        )
        """,
        payload,
    )
    row = get(conn, int(cursor.lastrowid))
    if row is None:
        raise RuntimeError("活动创建后未能读取记录")
    return row


def update(
    conn: sqlite3.Connection,
    event_id: int,
    expected_version: int,
    fields: Mapping[str, Any],
) -> sqlite3.Row:
    """以乐观锁更新活动;版本不一致时抛出 StateConflictError。"""
    unknown = set(fields) - _EVENT_WRITABLE
    if unknown:
        raise ValueError(f"不支持的活动字段: {sorted(unknown)}")
    params: dict[str, Any] = {name: fields[name] for name in fields}
    parts = [f"{name} = :{name}" for name in fields]
    parts.append("updated_at = :updated_at")
    parts.append("version = version + 1")
    params["updated_at"] = iso_now()
    params["event_id"] = event_id
    params["expected_version"] = expected_version
    cursor = conn.execute(
        f"UPDATE events SET {', '.join(parts)} "
        "WHERE id = :event_id AND version = :expected_version",
        params,
    )
    if cursor.rowcount != 1:
        raise StateConflictError("活动已被修改或版本不一致,请刷新后重试")
    row = get(conn, event_id)
    if row is None:
        raise NotFoundError("活动不存在")
    return row


def bump_version(
    conn: sqlite3.Connection,
    event_id: int,
    expected_version: int | None = None,
) -> bool:
    """递增活动版本号,返回是否更新成功。"""
    if expected_version is None:
        cursor = conn.execute(
            "UPDATE events SET version = version + 1, updated_at = ? WHERE id = ?",
            (iso_now(), event_id),
        )
    else:
        cursor = conn.execute(
            "UPDATE events SET version = version + 1, updated_at = ? "
            "WHERE id = ? AND version = ?",
            (iso_now(), event_id, expected_version),
        )
    return cursor.rowcount == 1


def list_by_organizer(
    conn: sqlite3.Connection,
    organizer_id: int,
    limit: int | None = None,
) -> list[sqlite3.Row]:
    """列出组织者的活动,按更新时间倒序。"""
    sql = "SELECT * FROM events WHERE organizer_id = ? ORDER BY updated_at DESC, id DESC"
    params: list[Any] = [organizer_id]
    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)
    return conn.execute(sql, params).fetchall()


def list_by_status(
    conn: sqlite3.Connection,
    status: str | None,
    limit: int | None = None,
) -> list[sqlite3.Row]:
    """按状态列出活动;status 为 None 时返回全部。"""
    sql = "SELECT * FROM events"
    params: list[Any] = []
    if status is not None:
        sql += " WHERE status = ?"
        params.append(status)
    sql += " ORDER BY created_at DESC, id DESC"
    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)
    return conn.execute(sql, params).fetchall()


def _truthy(value: object) -> bool:
    """把 has_tickets 等查询参数转为布尔值。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return False


def _like_pattern(keyword: str) -> str:
    """转义 LIKE 通配符后拼成包含匹配模式。"""
    escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _search_clauses(filters: Mapping[str, Any]) -> tuple[str, list[Any]]:
    """根据筛选条件拼装 WHERE 子句与参数。"""
    clauses = ["e.status = 'PUBLISHED'"]
    params: list[Any] = []
    keyword = str(filters.get("keyword") or "").strip()
    if keyword:
        like = _like_pattern(keyword)
        clauses.append(
            f"(e.title LIKE ?{_LIKE_ESCAPE} OR e.venue LIKE ?{_LIKE_ESCAPE} "
            f"OR e.city LIKE ?{_LIKE_ESCAPE} OR e.description LIKE ?{_LIKE_ESCAPE})"
        )
        params.extend([like, like, like, like])
    event_type = str(filters.get("type") or "").strip()
    if event_type:
        clauses.append("e.type = ?")
        params.append(event_type)
    city = str(filters.get("city") or "").strip()
    if city:
        clauses.append("e.city = ?")
        params.append(city)
    date_from = filters.get("date_from")
    if date_from:
        clauses.append(
            "EXISTS (SELECT 1 FROM sessions s WHERE s.event_id = e.id AND s.end_time > ?)"
        )
        params.append(str(date_from))
    date_to = filters.get("date_to")
    if date_to:
        clauses.append(
            "EXISTS (SELECT 1 FROM sessions s WHERE s.event_id = e.id AND s.start_time < ?)"
        )
        params.append(str(date_to))
    if _truthy(filters.get("has_tickets")):
        clauses.append(
            "EXISTS (SELECT 1 FROM sessions s JOIN ticket_types tt "
            "ON tt.session_id = s.id WHERE s.event_id = e.id "
            "AND tt.reserved < tt.quota AND s.signup_deadline > ?)"
        )
        params.append(str(filters.get("now") or iso_now()))
    return " AND ".join(clauses), params


def search(
    conn: sqlite3.Connection,
    filters: Mapping[str, Any],
) -> tuple[list[sqlite3.Row], int]:
    """按关键词、类型、城市、时间、余票筛选活动并分页,返回行与总数。"""
    where, params = _search_clauses(filters)
    sort = str(filters.get("sort") or "recommend")
    order = _ORDER_CLAUSES.get(sort, _ORDER_CLAUSES["recommend"])
    page, page_size = normalize_page(
        filters.get("page"),
        filters.get("page_size"),
        DEFAULT_PAGE_SIZE,
    )
    total_row = conn.execute(
        f"SELECT COUNT(*) AS total FROM events e WHERE {where}",
        params,
    ).fetchone()
    total = int(total_row["total"]) if total_row is not None else 0
    rows = conn.execute(
        f"SELECT e.*, {_NEXT_START_SQL} AS next_start, {_MIN_PRICE_SQL} AS min_price "
        f"FROM events e WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
        [*params, page_size, (page - 1) * page_size],
    ).fetchall()
    return rows, total


def get_session(conn: sqlite3.Connection, session_id: int) -> sqlite3.Row | None:
    """按主键查询场次。"""
    return conn.execute(
        f"SELECT {_SESSION_COLUMNS} FROM sessions WHERE id = ?",
        (session_id,),
    ).fetchone()


def list_sessions(conn: sqlite3.Connection, event_id: int) -> list[sqlite3.Row]:
    """按开始时间列出活动的全部场次。"""
    return conn.execute(
        f"SELECT {_SESSION_COLUMNS} FROM sessions WHERE event_id = ? "
        "ORDER BY start_time, id",
        (event_id,),
    ).fetchall()


def insert_session(
    conn: sqlite3.Connection,
    event_id: int,
    data: Mapping[str, Any],
) -> sqlite3.Row:
    """插入场次并返回新行。"""
    payload = {"event_id": event_id}
    for name in _SESSION_WRITABLE:
        payload[name] = data[name]
    cursor = conn.execute(
        """
        INSERT INTO sessions (
            event_id, name, start_time, end_time, checkin_start, checkin_end, signup_deadline
        ) VALUES (
            :event_id, :name, :start_time, :end_time, :checkin_start, :checkin_end,
            :signup_deadline
        )
        """,
        payload,
    )
    row = get_session(conn, int(cursor.lastrowid))
    if row is None:
        raise RuntimeError("场次创建后未能读取记录")
    return row


def update_session(
    conn: sqlite3.Connection,
    session_id: int,
    fields: Mapping[str, Any],
) -> sqlite3.Row:
    """更新场次字段并返回新行。"""
    unknown = set(fields) - _SESSION_WRITABLE
    if unknown:
        raise ValueError(f"不支持的场次字段: {sorted(unknown)}")
    if fields:
        assignments = ", ".join(f"{name} = :{name}" for name in fields)
        params = dict(fields)
        params["session_id"] = session_id
        conn.execute(
            f"UPDATE sessions SET {assignments} WHERE id = :session_id",
            params,
        )
    row = get_session(conn, session_id)
    if row is None:
        raise NotFoundError("场次不存在")
    return row


def delete_sessions(conn: sqlite3.Connection, event_id: int) -> int:
    """删除活动下全部场次(级联删除票种),返回删除行数。"""
    cursor = conn.execute("DELETE FROM sessions WHERE event_id = ?", (event_id,))
    return cursor.rowcount


def get_ticket_type(conn: sqlite3.Connection, ticket_type_id: int) -> sqlite3.Row | None:
    """按主键查询票种。"""
    return conn.execute(
        f"SELECT {_TICKET_TYPE_COLUMNS} FROM ticket_types WHERE id = ?",
        (ticket_type_id,),
    ).fetchone()


def list_ticket_types(conn: sqlite3.Connection, session_id: int) -> list[sqlite3.Row]:
    """按主键列出场次的全部票种。"""
    return conn.execute(
        f"SELECT {_TICKET_TYPE_COLUMNS} FROM ticket_types WHERE session_id = ? ORDER BY id",
        (session_id,),
    ).fetchall()


def insert_ticket_type(
    conn: sqlite3.Connection,
    session_id: int,
    name: str,
    price_cents: int,
    quota: int,
) -> sqlite3.Row:
    """插入票种并返回新行。"""
    cursor = conn.execute(
        """
        INSERT INTO ticket_types (session_id, name, price_cents, quota, reserved)
        VALUES (?, ?, ?, ?, 0)
        """,
        (session_id, name, price_cents, quota),
    )
    row = get_ticket_type(conn, int(cursor.lastrowid))
    if row is None:
        raise RuntimeError("票种创建后未能读取记录")
    return row


def update_ticket_type(
    conn: sqlite3.Connection,
    ticket_type_id: int,
    fields: Mapping[str, Any],
) -> sqlite3.Row:
    """更新票种字段并返回新行。"""
    unknown = set(fields) - _TICKET_TYPE_WRITABLE
    if unknown:
        raise ValueError(f"不支持的票种字段: {sorted(unknown)}")
    if fields:
        assignments = ", ".join(f"{name} = :{name}" for name in fields)
        params = dict(fields)
        params["ticket_type_id"] = ticket_type_id
        conn.execute(
            f"UPDATE ticket_types SET {assignments} WHERE id = :ticket_type_id",
            params,
        )
    row = get_ticket_type(conn, ticket_type_id)
    if row is None:
        raise NotFoundError("票种不存在")
    return row


def delete_ticket_type(conn: sqlite3.Connection, ticket_type_id: int) -> int:
    """删除票种,返回删除行数(存在报名时由外键拒绝)。"""
    cursor = conn.execute("DELETE FROM ticket_types WHERE id = ?", (ticket_type_id,))
    return cursor.rowcount


def try_reserve(conn: sqlite3.Connection, ticket_type_id: int) -> bool:
    """以单条条件更新占用一个名额,成功返回 True。"""
    cursor = conn.execute(
        "UPDATE ticket_types SET reserved = reserved + 1 "
        "WHERE id = ? AND reserved < quota",
        (ticket_type_id,),
    )
    return cursor.rowcount == 1


def release(conn: sqlite3.Connection, ticket_type_id: int) -> bool:
    """以单条条件更新释放一个名额,成功返回 True。"""
    cursor = conn.execute(
        "UPDATE ticket_types SET reserved = reserved - 1 "
        "WHERE id = ? AND reserved > 0",
        (ticket_type_id,),
    )
    return cursor.rowcount == 1


def release_many(conn: sqlite3.Connection, ticket_type_id: int, count: int) -> bool:
    """一次性释放 count 个名额;reserved 不足时返回 False(取消活动时批量释放)。"""
    if count <= 0:
        return True
    cursor = conn.execute(
        "UPDATE ticket_types SET reserved = reserved - ? "
        "WHERE id = ? AND reserved >= ?",
        (count, ticket_type_id, count),
    )
    return cursor.rowcount == 1


def delete_session(conn: sqlite3.Connection, session_id: int) -> int:
    """删除单个场次,返回删除行数(存在报名时由外键拒绝)。"""
    cursor = conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
    return cursor.rowcount
