"""服务层公共工具:连接注入、事务、权限守卫、字段校验与分页。"""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from app import clock, db
from app.errors import AuthError, ForbiddenError, NotFoundError, ValidationError
from app.models import CurrentUser
from app.repositories import events as event_repo
from app.security import require_role
from app.validators import normalize_page


# pylint: disable=contextmanager-generator-missing-cleanup
class Service:
    """服务基类:构造时可注入连接(测试/嵌入事务),否则取请求连接。"""

    def __init__(self, conn: sqlite3.Connection | None = None) -> None:
        self._conn = conn

    def _db(self) -> sqlite3.Connection:
        """返回当前服务使用的数据库连接。"""
        return self._conn if self._conn is not None else db.get_db()

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:  # pylint: disable=contextmanager-generator-missing-cleanup
        """开启写事务(BEGIN IMMEDIATE),嵌套时退化为保存点。"""
        with db.transaction(immediate=True, conn=self._conn) as conn:
            yield conn


def as_iso(now: datetime | None = None) -> str:
    """把注入的参考时间或当前时间统一格式化为秒级 UTC ISO 字符串。"""
    return clock.iso_now() if now is None else clock.to_iso(now)


def require_actor(actor: CurrentUser | None) -> CurrentUser:
    """要求已登录,否则 401。"""
    if actor is None:
        raise AuthError("请先登录")
    return actor


def require_self(actor: CurrentUser | None, owner_id: int, message: str = "无权操作该资源") -> CurrentUser:
    """严格本人校验:管理员不自动放行(对象级权限)。"""
    user = require_actor(actor)
    if user.id != owner_id:
        raise ForbiddenError(message)
    return user


def require_role_of(actor: CurrentUser | None, *codes: str) -> CurrentUser:
    """要求具备任一角色(security.require_role 的薄包装)。"""
    return require_role(actor, *codes)


def get_event(conn: sqlite3.Connection, event_id: int) -> sqlite3.Row:
    """读取活动,不存在时 404。"""
    row = event_repo.get(conn, event_id)
    if row is None:
        raise NotFoundError("活动不存在")
    return row


def get_session(conn: sqlite3.Connection, session_id: int) -> sqlite3.Row:
    """读取场次,不存在时 404。"""
    row = event_repo.get_session(conn, session_id)
    if row is None:
        raise NotFoundError("场次不存在")
    return row


def get_ticket_type(conn: sqlite3.Connection, ticket_type_id: int) -> sqlite3.Row:
    """读取票种,不存在时 404。"""
    row = event_repo.get_ticket_type(conn, ticket_type_id)
    if row is None:
        raise NotFoundError("票种不存在")
    return row


def text_field(
    value: Any,
    field: str,
    min_len: int = 1,
    max_len: int = 200,
) -> str:
    """校验必填文本并去除首尾空白。"""
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field}不能为空")
    text = value.strip()
    if len(text) < min_len or len(text) > max_len:
        raise ValidationError(f"{field}长度需为 {min_len}–{max_len} 个字符")
    return text


def optional_text(value: Any, field: str, max_len: int = 500) -> str | None:
    """校验可选文本;空值归一为 None。"""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValidationError(f"{field}必须是文本")
    text = value.strip()
    if not text:
        return None
    if len(text) > max_len:
        raise ValidationError(f"{field}不能超过 {max_len} 个字符")
    return text


def int_field(
    value: Any,
    field: str,
    min_value: int,
    max_value: int,
) -> int:
    """校验整数范围。"""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{field}必须是整数")
    if value < min_value or value > max_value:
        raise ValidationError(f"{field}需在 {min_value}–{max_value} 之间")
    return value


def parse_time(value: Any, field: str) -> datetime:
    """解析 ISO 时间,失败转为 400 校验错误。"""
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field}不能为空")
    try:
        return clock.parse_iso(value)
    except ValueError as exc:
        raise ValidationError(f"{field}格式不正确,应为 ISO 8601 时间") from exc


def page_filters(filters: dict[str, Any] | None) -> tuple[dict[str, Any], int, int]:
    """从过滤字典中取出分页参数并返回规范化副本。"""
    merged = dict(filters or {})
    page, page_size = normalize_page(merged.get("page"), merged.get("page_size"))
    return merged, page, page_size


def page_payload(
    items: list[Any],
    total: int,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    """构造统一的分页响应结构(Page 风格 dict)。"""
    pages = math.ceil(total / page_size) if total else 0
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
    }
