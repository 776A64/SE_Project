"""数据访问层:全部函数以 sqlite3.Connection 作为第一个参数。"""

from __future__ import annotations

from app.repositories import (
    checkin_assignments,
    checkins,
    events,
    logs,
    registrations,
    tickets,
    users,
    waitlist,
)
from app.repositories.events import release, try_reserve

__all__ = [
    "checkin_assignments",
    "checkins",
    "events",
    "logs",
    "registrations",
    "release",
    "tickets",
    "try_reserve",
    "users",
    "waitlist",
]
