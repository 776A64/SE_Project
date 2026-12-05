"""操作日志数据访问。"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from typing import Any

from app.clock import iso_now
from app.validators import normalize_page

DEFAULT_PAGE_SIZE = 20
_COLUMNS = (
    "id, actor_id, actor_role, object_type, object_id, action, before_status, "
    "after_status, result, detail, request_id, ip, created_at"
)


def insert(conn: sqlite3.Connection, data: Mapping[str, Any]) -> sqlite3.Row:
    """插入操作日志并返回新行。"""
    payload = {
        "actor_id": data.get("actor_id"),
        "actor_role": data["actor_role"],
        "object_type": data["object_type"],
        "object_id": data.get("object_id"),
        "action": data["action"],
        "before_status": data.get("before_status"),
        "after_status": data.get("after_status"),
        "result": data.get("result", "SUCCESS"),
        "detail": data.get("detail"),
        "request_id": data.get("request_id"),
        "ip": data.get("ip"),
        "created_at": data.get("created_at", iso_now()),
    }
    cursor = conn.execute(
        """
        INSERT INTO operation_logs (
            actor_id, actor_role, object_type, object_id, action, before_status,
            after_status, result, detail, request_id, ip, created_at
        ) VALUES (
            :actor_id, :actor_role, :object_type, :object_id, :action, :before_status,
            :after_status, :result, :detail, :request_id, :ip, :created_at
        )
        """,
        payload,
    )
    row = conn.execute(
        f"SELECT {_COLUMNS} FROM operation_logs WHERE id = ?",
        (int(cursor.lastrowid),),
    ).fetchone()
    if row is None:
        raise RuntimeError("操作日志创建后未能读取记录")
    return row


def _end_of_day(value: object) -> str:
    """仅日期(YYYY-MM-DD)时补齐到当天 23:59:59Z,完整时间原样返回。"""
    text = str(value).strip()
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        return f"{text}T23:59:59Z"
    return text


def query(
    conn: sqlite3.Connection,
    filters: Mapping[str, Any],
) -> tuple[list[sqlite3.Row], int]:
    """按时间、操作人、动作、对象类型筛选日志并分页,返回行与总数。"""
    clauses: list[str] = []
    params: list[Any] = []
    date_from = filters.get("date_from")
    if date_from:
        clauses.append("l.created_at >= ?")
        params.append(str(date_from))
    date_to = filters.get("date_to")
    if date_to:
        clauses.append("l.created_at <= ?")
        params.append(_end_of_day(date_to))
    actor_id = filters.get("actor_id")
    if actor_id not in (None, ""):
        clauses.append("l.actor_id = ?")
        params.append(int(actor_id))
    action = str(filters.get("action") or "").strip()
    if action:
        clauses.append("l.action = ?")
        params.append(action)
    object_type = str(filters.get("object_type") or "").strip()
    if object_type:
        clauses.append("l.object_type = ?")
        params.append(object_type)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    page, page_size = normalize_page(
        filters.get("page"),
        filters.get("page_size"),
        DEFAULT_PAGE_SIZE,
    )
    total_row = conn.execute(
        f"SELECT COUNT(*) AS total FROM operation_logs l{where}",
        params,
    ).fetchone()
    total = int(total_row["total"]) if total_row is not None else 0
    rows = conn.execute(
        f"SELECT l.*, u.display_name AS actor_name "
        f"FROM operation_logs l LEFT JOIN users u ON u.id = l.actor_id{where} "
        "ORDER BY l.created_at DESC, l.id DESC LIMIT ? OFFSET ?",
        [*params, page_size, (page - 1) * page_size],
    ).fetchall()
    return rows, total
