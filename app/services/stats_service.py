"""统计服务：管理员看全平台，组织者看本人活动，全部只读。"""

from __future__ import annotations

import sqlite3
from typing import Any

from app.db import get_db
from app.errors import ForbiddenError, NotFoundError, ValidationError
from app.models import CurrentUser
from app.repositories import events as events_repo
from app.repositories import stats as stats_repo
from app.security import require_role

ADMIN_ROLE = "ADMIN"
ORGANIZER_ROLE = "ORGANIZER"
DEFAULT_TREND_DAYS = 14
MAX_TREND_DAYS = 366
STATS_ROLES: tuple[str, ...] = (ORGANIZER_ROLE, ADMIN_ROLE)


def _authorize_event(
    conn: sqlite3.Connection,
    actor: CurrentUser | None,
    event_id: int | None,
) -> sqlite3.Row | None:
    """校验统计权限并返回活动行。

    ADMIN 可查全平台（event_id 为 None 时返回 None）；ORGANIZER 必须指定本人活动。
    """
    require_role(actor, *STATS_ROLES)
    assert actor is not None  # require_role 已保证非空，便于类型检查
    if event_id is None:
        if actor.has_role(ADMIN_ROLE):
            return None
        raise ValidationError("请先选择活动")
    row = events_repo.get(conn, event_id)
    if row is None:
        raise NotFoundError("活动不存在")
    if actor.has_role(ADMIN_ROLE):
        return row
    if int(row["organizer_id"]) != actor.id:
        raise ForbiddenError("无权查看该活动的统计")
    return row


def _rollup_sessions(sessions: list[dict[str, Any]]) -> None:
    """按场次汇总票种的名额与报名计数,供场次分布图使用。"""
    for session in sessions:
        types = session.get("ticket_types") or []
        session["quota"] = sum(int(item["quota"]) for item in types)
        session["reserved"] = sum(int(item["reserved"]) for item in types)
        session["confirmed"] = sum(int(item["confirmed"]) for item in types)
        session["confirmed_count"] = session["confirmed"]
        session["checked_in"] = sum(int(item["checked_in"]) for item in types)
        session["checked_in_count"] = session["checked_in"]


def _validate_days(days: int) -> int:
    """校验趋势天数范围，非法时抛 ValidationError。"""
    if isinstance(days, bool) or not isinstance(days, int):
        raise ValidationError("统计天数必须是整数")
    if not 1 <= days <= MAX_TREND_DAYS:
        raise ValidationError(f"统计天数必须在 1 到 {MAX_TREND_DAYS} 之间")
    return days


class StatsService:
    """统计查询服务（只读，不开写事务）。"""

    def overview(
        self,
        actor: CurrentUser | None,
        event_id: int | None = None,
    ) -> dict[str, Any]:
        """返回统计页所需的富对象。

        包含活动信息、场次与票种、最多 500 条报名明细、指标汇总、14 天趋势
        与类型分布。ADMIN 的 event_id 可为 None（全平台），此时活动相关字段为空。
        活动起止时间取所有场次的最早开始与最晚结束（events 表本身无起止列）。
        """
        conn = get_db()
        row = _authorize_event(conn, actor, event_id)
        if event_id is None:
            details: dict[str, list[dict[str, Any]]] = {
                "sessions": [],
                "ticket_types": [],
            }
            registrations: list[dict[str, Any]] = []
            event_obj = None
        else:
            details = stats_repo.sessions_detail(conn, event_id)
            _rollup_sessions(details["sessions"])
            registrations = stats_repo.registration_details(conn, event_id)
            starts = [str(item["start_at"]) for item in details["sessions"]]
            ends = [str(item["end_at"]) for item in details["sessions"]]
            event_obj = {
                "id": int(row["id"]),
                "title": str(row["title"]),
                "type": str(row["type"]),
                "city": str(row["city"]),
                "venue": str(row["venue"]),
                "status": str(row["status"]),
                "start_at": min(starts) if starts else None,
                "end_at": max(ends) if ends else None,
                "cover": row["cover_color"],
                "version": int(row["version"]),
            }
        base = stats_repo.overview_summary(conn, event_id)
        return {
            "event": event_obj,
            "sessions": details["sessions"],
            "ticket_types": details["ticket_types"],
            "registrations": registrations,
            "summary": base,
            "trend": stats_repo.trend(conn, DEFAULT_TREND_DAYS, event_id),
            "by_type": stats_repo.by_type(conn, event_id),
        }

    def trend(
        self,
        actor: CurrentUser | None,
        days: int = DEFAULT_TREND_DAYS,
        event_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """返回最近 days 天的报名趋势，缺失日期补 0。"""
        conn = get_db()
        _authorize_event(conn, actor, event_id)
        return stats_repo.trend(conn, _validate_days(days), event_id)

    def by_type(
        self,
        actor: CurrentUser | None,
        event_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """按活动类型返回活动数与有效报名数。"""
        conn = get_db()
        _authorize_event(conn, actor, event_id)
        return stats_repo.by_type(conn, event_id)

    def by_session(
        self,
        actor: CurrentUser | None,
        event_id: int,
    ) -> list[dict[str, Any]]:
        """返回单个活动各场次的名额、已确认与已核验数据。"""
        conn = get_db()
        _authorize_event(conn, actor, event_id)
        return stats_repo.by_session(conn, event_id)
