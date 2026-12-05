"""统计与名单导出使用的聚合查询。

本模块只负责 SQL 聚合与行映射，不做权限判断；所有外部筛选值均通过命名参数传入。
"""

from __future__ import annotations

import sqlite3
from datetime import timedelta
from typing import Any

from app.clock import utc_now

# 有效报名（占用名额）的四种状态，与 schema 中 reserved 的口径一致。
VALID_STATUSES: tuple[str, ...] = ("PENDING", "CONFIRMED", "CHECKED_IN", "NO_SHOW")
# 已确认口径：包含已核验与未到场，均不再释放名额。
CONFIRMED_STATUSES: tuple[str, ...] = ("CONFIRMED", "CHECKED_IN", "NO_SHOW")
_VALID_SQL = "'PENDING', 'CONFIRMED', 'CHECKED_IN', 'NO_SHOW'"
_CONFIRMED_SQL = "'CONFIRMED', 'CHECKED_IN', 'NO_SHOW'"
_SUMMARY_SQL = f"""
    SELECT
      (SELECT COUNT(*) FROM events e
        WHERE (:event_id IS NULL OR e.id = :event_id)) AS events,
      (SELECT COUNT(*) FROM events e
        WHERE e.status = 'PUBLISHED'
          AND (:event_id IS NULL OR e.id = :event_id)) AS published,
      (SELECT COUNT(*) FROM registrations r
        WHERE r.status IN ({_VALID_SQL})
          AND (:event_id IS NULL OR r.event_id = :event_id)) AS registrations,
      (SELECT COUNT(*) FROM registrations r
        WHERE (:event_id IS NULL OR r.event_id = :event_id)) AS registrations_total,
      (SELECT COUNT(*) FROM registrations r
        WHERE r.status IN ({_CONFIRMED_SQL})
          AND (:event_id IS NULL OR r.event_id = :event_id)) AS confirmed,
      (SELECT COUNT(*) FROM checkins c
        JOIN registrations r ON r.id = c.registration_id
        WHERE c.result = 'OK' AND r.status = 'CHECKED_IN'
          AND (:event_id IS NULL OR r.event_id = :event_id)) AS checked_in,
      (SELECT COUNT(*) FROM registrations r
        WHERE r.status = 'CANCELLED'
          AND (:event_id IS NULL OR r.event_id = :event_id)) AS cancelled,
      (SELECT COUNT(*) FROM waitlist w
        WHERE w.status = 'WAITING'
          AND (:event_id IS NULL OR w.event_id = :event_id)) AS waitlist,
      (SELECT COUNT(*) FROM registrations r
        WHERE r.status = 'PENDING'
          AND (:event_id IS NULL OR r.event_id = :event_id)) AS pending,
      (SELECT COALESCE(SUM(tt.quota), 0) FROM ticket_types tt
        JOIN sessions s ON s.id = tt.session_id
        WHERE (:event_id IS NULL OR s.event_id = :event_id)) AS quota,
      (SELECT COALESCE(SUM(tt.reserved), 0) FROM ticket_types tt
        JOIN sessions s ON s.id = tt.session_id
        WHERE (:event_id IS NULL OR s.event_id = :event_id)) AS reserved
"""
_BY_TYPE_SQL = f"""
    SELECT e.type AS type,
           COUNT(DISTINCT e.id) AS events,
           COUNT(r.id) AS registrations
    FROM events e
    LEFT JOIN registrations r
      ON r.event_id = e.id AND r.status IN ({_VALID_SQL})
    WHERE (:event_id IS NULL OR e.id = :event_id)
    GROUP BY e.type
    ORDER BY e.type
"""
_BY_SESSION_SQL = f"""
    SELECT s.id AS session_id,
           s.name AS name,
           s.start_time AS start_time,
           COALESCE(tt.quota, 0) AS quota,
           COALESCE(tt.reserved, 0) AS reserved,
           (SELECT COUNT(*) FROM registrations r
             WHERE r.session_id = s.id AND r.status IN ({_CONFIRMED_SQL}))
             AS confirmed,
           (SELECT COUNT(*) FROM checkins c
             JOIN registrations r ON r.id = c.registration_id
             WHERE r.session_id = s.id AND c.result = 'OK'
               AND r.status = 'CHECKED_IN') AS checked_in
    FROM sessions s
    LEFT JOIN (
        SELECT session_id, SUM(quota) AS quota, SUM(reserved) AS reserved
        FROM ticket_types GROUP BY session_id
    ) tt ON tt.session_id = s.id
    WHERE s.event_id = :event_id
    ORDER BY s.start_time, s.id
"""
_SESSIONS_SQL = """
    SELECT s.id AS session_id,
           s.name AS name,
           s.start_time AS start_time,
           s.end_time AS end_time,
           s.checkin_start AS checkin_start,
           s.checkin_end AS checkin_end,
           s.signup_deadline AS signup_deadline,
           tt.id AS ticket_type_id,
           tt.name AS ticket_type_name,
           tt.price_cents AS price_cents,
           tt.quota AS quota,
           tt.reserved AS reserved,
           COALESCE(rc.registered, 0) AS registered,
           COALESCE(rc.confirmed, 0) AS confirmed,
           COALESCE(rc.checked_in, 0) AS checked_in
    FROM sessions s
    LEFT JOIN ticket_types tt ON tt.session_id = s.id
    LEFT JOIN (
        SELECT session_id, ticket_type_id,
               SUM(CASE WHEN status IN ('PENDING', 'CONFIRMED', 'CHECKED_IN', 'NO_SHOW')
                        THEN 1 ELSE 0 END) AS registered,
               SUM(CASE WHEN status IN ('CONFIRMED', 'CHECKED_IN')
                        THEN 1 ELSE 0 END) AS confirmed,
               SUM(CASE WHEN status = 'CHECKED_IN' THEN 1 ELSE 0 END) AS checked_in
        FROM registrations
        WHERE event_id = :event_id
        GROUP BY session_id, ticket_type_id
    ) rc ON rc.session_id = s.id AND rc.ticket_type_id = tt.id
    WHERE s.event_id = :event_id
    ORDER BY s.start_time, s.id, tt.id
"""
_DETAIL_SQL = """
    SELECT r.id AS id,
           u.display_name AS display_name,
           u.phone AS phone,
           r.status AS status,
           tt.name AS ticket_type_name,
           s.name AS session_name,
           t.ticket_no AS ticket_no,
           r.created_at AS created_at,
           r.confirmed_at AS confirmed_at,
           c.checked_at AS checked_at
    FROM registrations r
    JOIN users u ON u.id = r.user_id
    JOIN ticket_types tt ON tt.id = r.ticket_type_id
    JOIN sessions s ON s.id = r.session_id
    LEFT JOIN tickets t ON t.registration_id = r.id
    LEFT JOIN checkins c ON c.registration_id = r.id AND c.result = 'OK'
    WHERE r.event_id = :event_id
    ORDER BY r.created_at DESC, r.id DESC
    LIMIT :limit
"""
_EXPORT_SQL = """
    SELECT r.id AS registration_id,
           e.title AS event_title,
           s.name AS session_name,
           tt.name AS ticket_type_name,
           tt.price_cents AS price_cents,
           u.display_name AS display_name,
           u.phone AS phone,
           r.status AS status,
           r.created_at AS created_at,
           r.confirmed_at AS confirmed_at,
           t.ticket_no AS ticket_no,
           c.checked_at AS checked_at
    FROM registrations r
    JOIN events e ON e.id = r.event_id
    JOIN sessions s ON s.id = r.session_id
    JOIN ticket_types tt ON tt.id = r.ticket_type_id
    JOIN users u ON u.id = r.user_id
    LEFT JOIN tickets t ON t.registration_id = r.id
    LEFT JOIN checkins c ON c.registration_id = r.id AND c.result = 'OK'
    WHERE (:event_id IS NULL OR r.event_id = :event_id)
    ORDER BY r.created_at DESC, r.id DESC
"""


def _summary_row(
    conn: sqlite3.Connection,
    event_id: int | None,
) -> sqlite3.Row:
    """执行汇总查询并返回原始行。"""
    row = conn.execute(_SUMMARY_SQL, {"event_id": event_id}).fetchone()
    if row is None:  # pragma: no cover - 聚合查询恒返回一行
        raise RuntimeError("统计查询未返回结果")
    return row


def summary(
    conn: sqlite3.Connection,
    event_id: int | None = None,
) -> dict[str, Any]:
    """返回总量统计。

    ``registrations`` 只统计 PENDING/CONFIRMED/CHECKED_IN/NO_SHOW 四种有效状态，
    ``registrations_total`` 统计全部报名（含 CANCELLED/EXPIRED）；
    ``checked_in`` 只统计 result='OK' 且报名为 CHECKED_IN 的核验记录；
    ``checkin_rate`` = checked_in / confirmed，confirmed 为 0 时取 0.0。
    """
    row = _summary_row(conn, event_id)
    confirmed = int(row["confirmed"])
    checked_in = int(row["checked_in"])
    rate = round(checked_in / confirmed, 4) if confirmed else 0.0
    return {
        "events": int(row["events"]),
        "published": int(row["published"]),
        "registrations": int(row["registrations"]),
        "registrations_total": int(row["registrations_total"]),
        "confirmed": confirmed,
        "checked_in": checked_in,
        "cancelled": int(row["cancelled"]),
        "waitlist": int(row["waitlist"]),
        "checkin_rate": rate,
    }


def overview_summary(
    conn: sqlite3.Connection,
    event_id: int | None = None,
) -> dict[str, Any]:
    """返回统计页指标卡所需口径：报名、确认、核验、待确认、取消、候补与名额。

    统计页的“报名总数”需要与报名明细列表条数一致，因此这里的 ``registrations``
    使用全量报名（含 CANCELLED/EXPIRED），不同于 :func:`summary` 的有效报名口径。
    """
    row = _summary_row(conn, event_id)
    confirmed = int(row["confirmed"])
    checked_in = int(row["checked_in"])
    return {
        "registrations": int(row["registrations_total"]),
        "confirmed": confirmed,
        "checked_in": checked_in,
        "pending": int(row["pending"]),
        "cancelled": int(row["cancelled"]),
        "waitlist": int(row["waitlist"]),
        "quota": int(row["quota"]),
        "reserved": int(row["reserved"]),
        "checkin_rate": round(checked_in / confirmed, 4) if confirmed else 0.0,
    }


def trend(
    conn: sqlite3.Connection,
    days: int = 14,
    event_id: int | None = None,
) -> list[dict[str, Any]]:
    """返回最近 days 天（含今天，UTC）的报名趋势，缺失日期补 0。"""
    today = utc_now().date()
    start = today - timedelta(days=days - 1)
    rows = conn.execute(
        "SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS total "
        "FROM registrations "
        "WHERE substr(created_at, 1, 10) BETWEEN :start AND :end "
        "AND (:event_id IS NULL OR event_id = :event_id) "
        "GROUP BY day ORDER BY day",
        {
            "start": start.isoformat(),
            "end": today.isoformat(),
            "event_id": event_id,
        },
    ).fetchall()
    counts = {str(row["day"]): int(row["total"]) for row in rows}
    return [
        {
            "date": (start + timedelta(days=offset)).isoformat(),
            "count": counts.get((start + timedelta(days=offset)).isoformat(), 0),
        }
        for offset in range(days)
    ]


def by_type(
    conn: sqlite3.Connection,
    event_id: int | None = None,
) -> list[dict[str, Any]]:
    """按活动类型聚合活动数与有效报名数。"""
    rows = conn.execute(_BY_TYPE_SQL, {"event_id": event_id}).fetchall()
    return [
        {
            "type": str(row["type"]),
            "events": int(row["events"]),
            "registrations": int(row["registrations"]),
        }
        for row in rows
    ]


def by_session(
    conn: sqlite3.Connection,
    event_id: int,
) -> list[dict[str, Any]]:
    """按场次聚合名额、已确认报名数与已核验人数。"""
    rows = conn.execute(_BY_SESSION_SQL, {"event_id": event_id}).fetchall()
    return [
        {
            "session_id": int(row["session_id"]),
            "name": str(row["name"]),
            "start_time": str(row["start_time"]),
            "quota": int(row["quota"]),
            "reserved": int(row["reserved"]),
            "confirmed": int(row["confirmed"]),
            "checked_in": int(row["checked_in"]),
        }
        for row in rows
    ]


def sessions_detail(
    conn: sqlite3.Connection,
    event_id: int,
) -> dict[str, list[dict[str, Any]]]:
    """一次查询返回场次（含票种）与扁平票种列表，供统计页组装。"""
    rows = conn.execute(_SESSIONS_SQL, {"event_id": event_id}).fetchall()
    sessions: list[dict[str, Any]] = []
    flat_types: list[dict[str, Any]] = []
    grouped: dict[int, dict[str, Any]] = {}
    for row in rows:
        session_id = int(row["session_id"])
        session = grouped.get(session_id)
        if session is None:
            session = {
                "id": session_id,
                "name": str(row["name"]),
                "start_at": str(row["start_time"]),
                "end_at": str(row["end_time"]),
                "signup_deadline": str(row["signup_deadline"]),
                "checkin_start": str(row["checkin_start"]),
                "checkin_end": str(row["checkin_end"]),
                "ticket_types": [],
            }
            grouped[session_id] = session
            sessions.append(session)
        if row["ticket_type_id"] is None:
            continue
        quota = int(row["quota"])
        reserved = int(row["reserved"])
        ticket_type = {
            "id": int(row["ticket_type_id"]),
            "name": str(row["ticket_type_name"]),
            "price_cents": int(row["price_cents"]),
            "quota": quota,
            "reserved": reserved,
            "available": max(0, quota - reserved),
            "registered": int(row["registered"]),
            "confirmed": int(row["confirmed"]),
            "confirmed_count": int(row["confirmed"]),
            "checked_in": int(row["checked_in"]),
            "checked_in_count": int(row["checked_in"]),
        }
        session["ticket_types"].append(ticket_type)
        flat_types.append(
            {
                **ticket_type,
                "session_id": session_id,
                "session_name": session["name"],
            }
        )
    return {"sessions": sessions, "ticket_types": flat_types}


def registration_details(
    conn: sqlite3.Connection,
    event_id: int,
    limit: int = 500,
) -> list[dict[str, Any]]:
    """返回活动全部报名明细（不限状态，按报名时间倒序，最多 limit 条）。"""
    rows = conn.execute(
        _DETAIL_SQL,
        {"event_id": event_id, "limit": limit},
    ).fetchall()
    return [
        {
            "id": int(row["id"]),
            "display_name": str(row["display_name"]),
            "phone": row["phone"],
            "status": str(row["status"]),
            "ticket_type_name": str(row["ticket_type_name"]),
            "session_name": str(row["session_name"]),
            "ticket_no": row["ticket_no"],
            "created_at": str(row["created_at"]),
            "confirmed_at": row["confirmed_at"],
            "checked_at": row["checked_at"],
        }
        for row in rows
    ]


def export_rows(
    conn: sqlite3.Connection,
    event_id: int | None = None,
) -> list[sqlite3.Row]:
    """返回名单导出所需的报名明细，一次 JOIN 查完，含已取消与已过期报名。"""
    return conn.execute(_EXPORT_SQL, {"event_id": event_id}).fetchall()
