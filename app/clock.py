"""UTC 时钟工具:统一秒级 ISO 8601 表示。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

ISO_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def utc_now() -> datetime:
    """返回去掉微秒的当前 UTC 时间。"""
    return datetime.now(UTC).replace(microsecond=0)


def to_iso(moment: datetime) -> str:
    """把 datetime 转为 UTC 秒级 ISO 字符串,例如 2026-12-05T07:00:00Z。"""
    moment = moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)
    return moment.strftime(ISO_FORMAT)


def iso_now() -> str:
    """返回当前 UTC 时间的 ISO 字符串。"""
    return to_iso(utc_now())


def parse_iso(text: str) -> datetime:
    """解析 ISO 8601 字符串,兼容 Z 结尾与显式时区偏移。"""
    if not isinstance(text, str):
        raise ValueError("时间必须是字符串")
    value = text.strip()
    if not value:
        raise ValueError("时间不能为空")
    if value.endswith(("Z", "z")):
        value = value[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"无法解析时间: {text}") from exc
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def add_seconds(moment: datetime, seconds: int) -> datetime:
    """返回在给定时间上增加指定秒数后的时间。"""
    return moment + timedelta(seconds=seconds)


def is_past(text: str, now: datetime | None = None) -> bool:
    """判断给定时间是否已到期(早于或等于参考时间)。"""
    reference = now if now is not None else utc_now()
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=UTC)
    return parse_iso(text) <= reference.astimezone(UTC)
