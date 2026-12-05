"""名单导出服务：生成带 BOM、CRLF 行尾并防公式注入的中文 CSV。"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from app.clock import parse_iso
from app.db import get_db
from app.errors import ForbiddenError, NotFoundError, ValidationError
from app.models import CurrentUser
from app.repositories import events as events_repo
from app.repositories import stats as stats_repo
from app.security import require_role

CSV_HEADERS: tuple[str, ...] = (
    "报名号",
    "活动",
    "场次",
    "票种",
    "姓名",
    "手机号",
    "状态",
    "金额",
    "报名时间",
    "确认时间",
    "票号",
    "核验时间",
)
STATUS_LABELS: dict[str, str] = {
    "PENDING": "待确认",
    "CONFIRMED": "已确认",
    "CHECKED_IN": "已核验",
    "NO_SHOW": "未到场",
    "CANCELLED": "已取消",
    "EXPIRED": "已过期",
}
# 规格 §4.2 要求展示层使用 Asia/Shanghai；固定 UTC+8 避免依赖系统 tzdata。
LOCAL_TIMEZONE = timezone(timedelta(hours=8))
BOM = "\ufeff"
# 以这些字符开头的单元格可能被表格软件当作公式执行，需前置单引号。
DANGEROUS_PREFIXES: tuple[str, ...] = ("=", "+", "-", "@", "\t", "\r")
EXPORT_ROLES: tuple[str, ...] = ("ORGANIZER", "ADMIN")


def _authorize_event(
    conn: sqlite3.Connection,
    actor: CurrentUser | None,
    event_id: int | None,
) -> None:
    """校验导出权限：ADMIN 可导出全平台，ORGANIZER 只能导出本人必填的活动。"""
    require_role(actor, *EXPORT_ROLES)
    assert actor is not None  # require_role 已保证非空，便于类型检查
    if event_id is None:
        if actor.has_role("ADMIN"):
            return
        raise ValidationError("请先选择活动")
    row = events_repo.get(conn, event_id)
    if row is None:
        raise NotFoundError("活动不存在")
    if actor.has_role("ADMIN"):
        return
    if int(row["organizer_id"]) != actor.id:
        raise ForbiddenError("无权导出该活动的名单")


def _escape_cell(value: Any) -> str:
    """按 RFC4180 转义单元格，并给公式起始字符加单引号。"""
    text = "" if value is None else str(value)
    if text.startswith(DANGEROUS_PREFIXES):
        text = f"'{text}"
    if any(mark in text for mark in (",", '"', "\r", "\n")):
        text = f'"{text.replace(chr(34), chr(34) * 2)}"'
    return text


def _format_time(value: Any) -> str:
    """把 UTC ISO 时间转为 Asia/Shanghai 的 YYYY-MM-DD HH:MM:SS，空值返回空串。"""
    if value is None or str(value).strip() == "":
        return ""
    text = str(value)
    try:
        moment = parse_iso(text)
    except ValueError:
        return text
    return moment.astimezone(LOCAL_TIMEZONE).strftime("%Y-%m-%d %H:%M:%S")


def _format_amount(price_cents: Any) -> str:
    """把整数分格式化为两位小数的元，例如 6800 -> 68.00。"""
    if price_cents is None:
        return ""
    cents = int(price_cents)
    sign = "-" if cents < 0 else ""
    absolute = abs(cents)
    return f"{sign}{absolute // 100}.{absolute % 100:02d}"


def _row_cells(row: sqlite3.Row) -> list[str]:
    """把一条报名明细映射为 CSV 列值。"""
    return [
        str(row["registration_id"]),
        str(row["event_title"]),
        str(row["session_name"]),
        str(row["ticket_type_name"]),
        str(row["display_name"]),
        "" if row["phone"] is None else str(row["phone"]),
        STATUS_LABELS.get(str(row["status"]), str(row["status"])),
        _format_amount(row["price_cents"]),
        _format_time(row["created_at"]),
        _format_time(row["confirmed_at"]),
        "" if row["ticket_no"] is None else str(row["ticket_no"]),
        _format_time(row["checked_at"]),
    ]


def _filename() -> str:
    """按导出时刻（Asia/Shanghai）生成 registrations-YYYYmmdd-HHMMSS.csv。"""
    stamp = datetime.now(LOCAL_TIMEZONE).strftime("%Y%m%d-%H%M%S")
    return f"registrations-{stamp}.csv"


class ExportService:
    """名单导出服务（只读）。"""

    def registrations_csv(
        self,
        actor: CurrentUser | None,
        event_id: int | None = None,
    ) -> tuple[str, str, int]:
        """返回 (文件名, CSV 文本, 数据行数)；文本带 BOM 且以 CRLF 分行。"""
        conn = get_db()
        _authorize_event(conn, actor, event_id)
        rows = stats_repo.export_rows(conn, event_id)
        lines = [",".join(_escape_cell(cell) for cell in CSV_HEADERS)]
        lines.extend(
            ",".join(_escape_cell(cell) for cell in _row_cells(row)) for row in rows
        )
        csv_text = BOM + "\r\n".join(lines) + "\r\n"
        return _filename(), csv_text, len(rows)
