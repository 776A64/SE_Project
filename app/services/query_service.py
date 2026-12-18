"""活动检索与详情查询服务:公开搜索、可见性控制与余票汇总。"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import Any

from app.errors import AppError, NotFoundError, ValidationError
from app.models import CurrentUser
from app.repositories import events as event_repo
from app.repositories import users as user_repo
from app.services.common import Service, page_payload, parse_time
from app.validators import normalize_page

SORTS = frozenset(
    {"recommend", "time_asc", "time_desc", "price_asc", "price_desc", "newest"}
)


@dataclass(slots=True)
class TicketTypeInfo:
    """详情中的票种与实时余票。"""

    id: int
    name: str
    price_cents: int
    quota: int
    reserved: int

    @property
    def available(self) -> int:
        """余票 = quota − reserved。"""
        return max(self.quota - self.reserved, 0)

    def to_dict(self) -> dict[str, Any]:
        """返回可 JSON 序列化的票种信息。"""
        return {
            "id": self.id,
            "name": self.name,
            "price_cents": self.price_cents,
            "quota": self.quota,
            "reserved": self.reserved,
            "available": self.available,
        }


@dataclass(slots=True)
class SessionInfo:
    """详情中的场次、检票窗与票种列表。"""

    id: int
    name: str
    start_time: str
    end_time: str
    checkin_start: str
    checkin_end: str
    signup_deadline: str
    ticket_types: list[TicketTypeInfo] = field(default_factory=list)

    @property
    def total_available(self) -> int:
        """该场次全部票种余票之和。"""
        return sum(item.available for item in self.ticket_types)

    @property
    def min_price(self) -> int | None:
        """该场次最低票价。"""
        prices = [item.price_cents for item in self.ticket_types]
        return min(prices) if prices else None

    def to_dict(self) -> dict[str, Any]:
        """返回可 JSON 序列化的场次信息。"""
        return {
            "id": self.id,
            "name": self.name,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "checkin_start": self.checkin_start,
            "checkin_end": self.checkin_end,
            "signup_deadline": self.signup_deadline,
            "ticket_types": [item.to_dict() for item in self.ticket_types],
            "total_available": self.total_available,
        }


@dataclass(slots=True)
class EventSummary:
    """列表与详情共用的活动摘要。"""

    id: int
    title: str
    type: str
    city: str
    venue: str
    cover_color: str
    promo_paid: int
    status: str
    organizer_id: int
    next_start: str | None = None
    min_price: int | None = None
    created_at: str = ""
    submitted_at: str | None = None
    approved_at: str | None = None
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        """返回可 JSON 序列化的活动摘要。"""
        return {
            "id": self.id,
            "title": self.title,
            "type": self.type,
            "city": self.city,
            "venue": self.venue,
            "cover_color": self.cover_color,
            "promo_paid": self.promo_paid,
            "status": self.status,
            "organizer_id": self.organizer_id,
            "next_start": self.next_start,
            "min_price": self.min_price,
            "created_at": self.created_at,
            "submitted_at": self.submitted_at,
            "approved_at": self.approved_at,
            "updated_at": self.updated_at,
        }


@dataclass(slots=True)
class EventDetail:
    """活动详情:摘要 + 描述 + 场次/票种/余票 + 组织者。"""

    summary: EventSummary
    description: str
    version: int
    reject_reason: str | None
    organizer_name: str
    sessions: list[SessionInfo] = field(default_factory=list)

    @property
    def total_available(self) -> int:
        """活动全部场次余票之和。"""
        return sum(item.total_available for item in self.sessions)

    def to_dict(self) -> dict[str, Any]:
        """返回扁平化的详情结构,便于 API 直接输出。"""
        payload = self.summary.to_dict()
        payload.update(
            {
                "description": self.description,
                "version": self.version,
                "reject_reason": self.reject_reason,
                "organizer_name": self.organizer_name,
                "total_available": self.total_available,
                "sessions": [item.to_dict() for item in self.sessions],
            }
        )
        return payload


def _summary_from_row(row: sqlite3.Row) -> EventSummary:
    """由 events 行构造摘要,兼容 search 的 next_start/min_price 附加列。"""
    keys = row.keys()
    return EventSummary(
        id=int(row["id"]),
        title=str(row["title"]),
        type=str(row["type"]),
        city=str(row["city"]),
        venue=str(row["venue"]),
        cover_color=str(row["cover_color"]),
        promo_paid=int(row["promo_paid"]),
        status=str(row["status"]),
        organizer_id=int(row["organizer_id"]),
        next_start=row["next_start"] if "next_start" in keys else None,
        min_price=row["min_price"] if "min_price" in keys else None,
        created_at=str(row["created_at"]),
        submitted_at=row["submitted_at"] if "submitted_at" in keys else None,
        approved_at=row["approved_at"] if "approved_at" in keys else None,
        updated_at=str(row["updated_at"]) if "updated_at" in keys else "",
    )


def _ticket_type_info(row: sqlite3.Row) -> TicketTypeInfo:
    """由 ticket_types 行构造票种信息。"""
    return TicketTypeInfo(
        id=int(row["id"]),
        name=str(row["name"]),
        price_cents=int(row["price_cents"]),
        quota=int(row["quota"]),
        reserved=int(row["reserved"]),
    )


def _session_info(conn: sqlite3.Connection, row: sqlite3.Row) -> SessionInfo:
    """装载场次及其票种。"""
    types = event_repo.list_ticket_types(conn, int(row["id"]))
    return SessionInfo(
        id=int(row["id"]),
        name=str(row["name"]),
        start_time=str(row["start_time"]),
        end_time=str(row["end_time"]),
        checkin_start=str(row["checkin_start"]),
        checkin_end=str(row["checkin_end"]),
        signup_deadline=str(row["signup_deadline"]),
        ticket_types=[_ticket_type_info(item) for item in types],
    )


class QueryService(Service):
    """活动搜索、详情与余票查询。"""

    def search(self, filters: dict[str, Any] | None = None) -> dict[str, Any]:
        """按关键词/城市/类型/时间/余票/排序分页检索已发布活动。"""
        params = dict(filters or {})
        self._validate_range(params)
        sort = str(params.get("sort") or "recommend")
        if sort not in SORTS:
            raise ValidationError("不支持的排序方式")
        conn = self._db()
        rows, total = event_repo.search(conn, params)
        page, page_size = normalize_page(
            params.get("page"),
            params.get("page_size"),
            event_repo.DEFAULT_PAGE_SIZE,
        )
        items = [_summary_from_row(row) for row in rows]
        return page_payload(items, total, page, page_size)

    def detail(self, event_id: int, actor: CurrentUser | None = None) -> EventDetail:
        """读取活动详情;未发布活动仅属主/管理员可见(否则 404 不泄露)。"""
        conn = self._db()
        row = self._visible_event(conn, event_id, actor)
        sessions = [
            _session_info(conn, item)
            for item in event_repo.list_sessions(conn, event_id)
        ]
        organizer = user_repo.get(conn, int(row["organizer_id"]))
        summary = _summary_from_row(row)
        if sessions:
            summary.next_start = sessions[0].start_time
            prices = [item.min_price for item in sessions if item.min_price is not None]
            summary.min_price = min(prices) if prices else None
        return EventDetail(
            summary=summary,
            description=str(row["description"]),
            version=int(row["version"]),
            reject_reason=row["reject_reason"],
            organizer_name=str(organizer["display_name"]) if organizer is not None else "",
            sessions=sessions,
        )

    def availability(
        self,
        event_id: int,
        session_id: int | None = None,
        actor: CurrentUser | None = None,
    ) -> dict[str, Any]:
        """返回活动/指定场次的票种余量;可见性规则与详情一致。"""
        conn = self._db()
        self._visible_event(conn, event_id, actor)
        if session_id is not None:
            session = event_repo.get_session(conn, session_id)
            if session is None or int(session["event_id"]) != event_id:
                raise NotFoundError("场次不存在")
            types = [
                _ticket_type_info(item).to_dict()
                for item in event_repo.list_ticket_types(conn, session_id)
            ]
            return {"session_id": session_id, "ticket_types": types}
        return {
            "event_id": event_id,
            "sessions": [
                _session_info(conn, item).to_dict()
                for item in event_repo.list_sessions(conn, event_id)
            ],
        }

    def _visible_event(
        self,
        conn: sqlite3.Connection,
        event_id: int,
        actor: CurrentUser | None,
    ) -> sqlite3.Row:
        """读取当前用户可见的活动;未发布活动仅属主/管理员可见,否则 404。"""
        row = event_repo.get(conn, event_id)
        if row is None:
            raise NotFoundError("活动不存在")
        if str(row["status"]) != "PUBLISHED":
            allowed = actor is not None and (
                actor.id == int(row["organizer_id"]) or "ADMIN" in actor.roles
            )
            if not allowed:
                raise NotFoundError("活动不存在")
        return row

    @staticmethod
    def _validate_range(params: dict[str, Any]) -> None:
        """校验时间范围,from > to 返回 400 INVALID_TIME_RANGE。"""
        date_from = params.get("date_from")
        date_to = params.get("date_to")
        if not date_from or not date_to:
            return
        start = parse_time(date_from, "开始日期")
        end = parse_time(date_to, "结束日期")
        if start > end:
            raise AppError("INVALID_TIME_RANGE", "开始日期不能晚于结束日期", 400)
