"""输入校验纯函数,失败时抛出带中文消息的 ValidationError。"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from app.clock import parse_iso, to_iso
from app.errors import ValidationError

MAX_PAGE_SIZE = 100


def require_text(
    value: object,
    field: str,
    min_len: int = 1,
    max_len: int = 200,
) -> str:
    """校验必填文本并返回去除首尾空白后的值。"""
    if not isinstance(value, str):
        raise ValidationError(f"{field} 必须是字符串")
    text = value.strip()
    length = len(text)
    if length < min_len:
        raise ValidationError(f"{field} 长度不能少于 {min_len} 个字符")
    if length > max_len:
        raise ValidationError(f"{field} 长度不能超过 {max_len} 个字符")
    return text


def require_int(
    value: object,
    field: str,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int:
    """校验整数(拒绝布尔值与小数),并检查上下界。"""
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValidationError(f"{field} 必须是整数")
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{field} 必须是整数") from exc
    if min_value is not None and number < min_value:
        raise ValidationError(f"{field} 不能小于 {min_value}")
    if max_value is not None and number > max_value:
        raise ValidationError(f"{field} 不能大于 {max_value}")
    return number


def require_enum(value: object, allowed: Iterable[str], field: str) -> str:
    """校验取值属于给定枚举集合。"""
    options = tuple(allowed)
    if not isinstance(value, str) or value not in options:
        joined = "/".join(options)
        raise ValidationError(f"{field} 取值必须是 {joined} 之一")
    return value


def parse_datetime_field(value: object, field: str) -> str:
    """把字符串或 datetime 解析为 UTC ISO 字符串。"""
    if isinstance(value, datetime):
        return to_iso(value)
    if not isinstance(value, str):
        raise ValidationError(f"{field} 必须是时间字符串")
    try:
        return to_iso(parse_iso(value))
    except ValueError as exc:
        raise ValidationError(f"{field} 不是合法时间: {value}") from exc


def require_time_range(start: object, end: object, field: str) -> tuple[str, str]:
    """校验时间区间,要求结束时间严格晚于开始时间。"""
    start_iso = parse_datetime_field(start, f"{field}开始时间")
    end_iso = parse_datetime_field(end, f"{field}结束时间")
    if end_iso <= start_iso:
        raise ValidationError(f"{field}结束时间必须晚于开始时间")
    return start_iso, end_iso


def _coerce_int(value: object, fallback: int) -> int:
    """把分页参数转为整数,失败时回退默认值。"""
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return fallback
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def normalize_page(
    page: object,
    page_size: object,
    default_size: int = 20,
) -> tuple[int, int]:
    """归一化分页参数:页码最小为 1,页大小限制在 1 到 100 之间。"""
    fallback_size = default_size if default_size > 0 else 1
    resolved_page = max(_coerce_int(page, 1), 1)
    resolved_size = _coerce_int(page_size, fallback_size)
    resolved_size = resolved_size if resolved_size >= 1 else fallback_size
    resolved_size = min(resolved_size, MAX_PAGE_SIZE)
    return resolved_page, resolved_size
