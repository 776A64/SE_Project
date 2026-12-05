"""服务层测试夹具:构造用户、活动、场次与已发布活动。"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

from app import clock
from app.models import CurrentUser
from app.repositories import users as user_repo
from app.services.event_service import EventService

T0 = clock.utc_now().replace(microsecond=0)


def iso(moment: datetime) -> str:
    """把测试时间转为数据库使用的 UTC ISO 字符串。"""
    return clock.to_iso(moment)


def make_user(conn: sqlite3.Connection, username: str, role: str = "PARTICIPANT") -> CurrentUser:
    """直接经仓储创建用户并授予角色,返回服务层 actor。"""
    row = user_repo.create(conn, username, "pbkdf2:sha256:600000$x$y", username)
    user_id = int(row["id"])
    user_repo.add_role(conn, user_id, role)
    return CurrentUser(id=user_id, display_name=username, roles=[role])


def session_payload(quota: int = 5, ticket_name: str = "普通票") -> dict:
    """构造一个时间窗覆盖 T0 的场次。"""
    return {
        "name": "晚场",
        "start_time": iso(T0 + timedelta(hours=1)),
        "end_time": iso(T0 + timedelta(hours=3)),
        "checkin_start": iso(T0 - timedelta(hours=1)),
        "checkin_end": iso(T0 + timedelta(hours=3)),
        "signup_deadline": iso(T0 + timedelta(minutes=30)),
        "ticket_types": [
            {"name": ticket_name, "price_cents": 8800, "quota": quota},
        ],
    }


def event_payload(quota: int = 5, title: str = "拾光音乐会") -> dict:
    """构造创建活动所需的最小合法载荷。"""
    return {
        "title": title,
        "type": "音乐会",
        "city": "上海",
        "venue": "拾光剧场",
        "description": "测试活动",
        "cover_color": "#1d4ed8",
        "sessions": [session_payload(quota)],
    }


def publish_event(
    conn: sqlite3.Connection,
    organizer: CurrentUser,
    admin: CurrentUser,
    quota: int = 5,
) -> tuple[int, int, int]:
    """创建、提交并审核发布活动,返回 (event_id, session_id, ticket_type_id)。"""
    service = EventService(conn)
    detail = service.create(organizer, event_payload(quota))
    event_id = detail.summary.id
    service.submit(organizer, event_id)
    service.approve(admin, event_id)
    published = service.get_visible(event_id, organizer)
    session = published.sessions[0]
    return event_id, session.id, session.ticket_types[0].id
