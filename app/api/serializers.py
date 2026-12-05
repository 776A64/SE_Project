"""API 序列化:把仓储行、服务对象与容器转成前端约定的 JSON 结构。"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from app.db import get_db
from app.repositories import events as event_repo
from app.repositories import registrations as reg_repo
from app.repositories import stats as stats_repo
from app.repositories import tickets as ticket_repo
from app.services.query_service import QueryService


def jsonable(value: Any) -> Any:  # pylint: disable=too-many-return-statements
    """把 Row、数据类与容器递归转成可 JSON 序列化的结构。"""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        return to_dict()
    keys = getattr(value, "keys", None)
    if callable(keys):
        return {key: jsonable(value[key]) for key in keys()}
    if isinstance(value, Mapping):
        return {key: jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(item) for item in value]
    return value


def user_payload(user: Any, roles: list[str]) -> dict[str, Any]:
    """登录/注册响应的用户结构:不含密码散列,附带角色列表。"""
    return {
        "id": int(user.id),
        "username": str(user.username),
        "display_name": str(user.display_name),
        "phone": user.phone,
        "roles": list(roles),
    }


def registration_items(rows: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """展开用户的报名列表,补齐 event/session/ticket_type 嵌套与票种价格。"""
    conn = get_db()
    items: list[dict[str, Any]] = []
    for row in rows:
        item = jsonable(row)
        ticket_type_id = item.get("ticket_type_id")
        ticket_type = (
            event_repo.get_ticket_type(conn, int(ticket_type_id)) if ticket_type_id else None
        )
        item["event"] = {
            "id": item.get("event_id"),
            "title": item.get("event_title") or "",
            "city": item.get("event_city") or "",
            "cover_color": item.get("event_cover_color") or "",
        }
        item["session"] = {
            "id": item.get("session_id"),
            "name": item.get("session_name") or "",
            "start_time": item.get("session_start_time"),
            "end_time": item.get("session_end_time"),
        }
        item["ticket_type"] = {
            "id": ticket_type_id,
            "name": item.get("ticket_type_name") or "",
            "price_cents": int(ticket_type["price_cents"]) if ticket_type is not None else 0,
        }
        items.append(item)
    return items


def ticket_items(user_id: int) -> list[dict[str, Any]]:
    """把用户的票券展开成票卡需要的扁平字段。"""
    conn = get_db()
    items: list[dict[str, Any]] = []
    for row in ticket_repo.list_by_user(conn, user_id):
        registration = reg_repo.get(conn, int(row["registration_id"]))
        if registration is None:
            continue
        session = event_repo.get_session(conn, int(registration["session_id"]))
        event = event_repo.get(conn, int(registration["event_id"]))
        ticket_type = event_repo.get_ticket_type(conn, int(registration["ticket_type_id"]))
        item = jsonable(row)
        item.update(_ticket_extra(registration, session, event, ticket_type))
        items.append(item)
    return items


def _ticket_extra(
    registration: Mapping[str, Any],
    session: Mapping[str, Any] | None,
    event: Mapping[str, Any] | None,
    ticket_type: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """构造票卡展示所需的扁平字段。"""
    return {
        "registration_status": str(registration["status"]),
        "session_id": int(registration["session_id"]),
        "event_id": int(registration["event_id"]),
        "event_title": str(event["title"]) if event is not None else "",
        "event_city": str(event["city"]) if event is not None else "",
        "event_venue": str(event["venue"]) if event is not None else "",
        "event_cover_color": str(event["cover_color"]) if event is not None else "",
        "session_name": str(session["name"]) if session is not None else "",
        "session_start_time": str(session["start_time"]) if session is not None else "",
        "session_end_time": str(session["end_time"]) if session is not None else "",
        "start_at": str(session["start_time"]) if session is not None else "",
        "ticket_type_name": str(ticket_type["name"]) if ticket_type is not None else "",
        "price_cents": int(ticket_type["price_cents"]) if ticket_type is not None else 0,
    }


def waitlist_items(rows: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """把候补记录展开成 my.js 需要的扁平字段。"""
    conn = get_db()
    items: list[dict[str, Any]] = []
    for row in rows:
        item = jsonable(row)
        session = event_repo.get_session(conn, int(row["session_id"]))
        event = event_repo.get(conn, int(row["event_id"]))
        ticket_type = event_repo.get_ticket_type(conn, int(row["ticket_type_id"]))
        item["event_title"] = str(event["title"]) if event is not None else ""
        item["event_city"] = str(event["city"]) if event is not None else ""
        item["session_name"] = str(session["name"]) if session is not None else ""
        item["session_start_time"] = str(session["start_time"]) if session is not None else ""
        item["ticket_type_name"] = str(ticket_type["name"]) if ticket_type is not None else ""
        item["price_cents"] = int(ticket_type["price_cents"]) if ticket_type is not None else 0
        items.append(item)
    return items


def recent_items(rows: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """为最近核验记录补齐场次名与活动名(checkin.js 直接读取)。"""
    conn = get_db()
    cache: dict[int, tuple[str, str]] = {}
    items: list[dict[str, Any]] = []
    for row in rows:
        item = jsonable(row)
        session_id = int(item["session_id"])
        if session_id not in cache:
            session = event_repo.get_session(conn, session_id)
            event = (
                event_repo.get(conn, int(session["event_id"])) if session is not None else None
            )
            cache[session_id] = (
                str(session["name"]) if session is not None else "",
                str(event["title"]) if event is not None else "",
            )
        item["session_name"], item["event_title"] = cache[session_id]
        items.append(item)
    return items


def organizer_item(row: Mapping[str, Any], actor: Any) -> dict[str, Any]:
    """组织者列表项:活动详情加上列表页需要的计数与价格字段。"""
    event_id = int(row["id"])
    payload = jsonable(QueryService().detail(event_id, actor))
    sessions = payload.get("sessions") or []
    payload["sessions"] = sessions
    payload["session_count"] = len(sessions)
    payload["min_price_cents"] = payload.get("min_price")
    payload["registration_count"] = int(
        stats_repo.overview_summary(get_db(), event_id)["registrations"]
    )
    # event_repo.list_by_* 都是 SELECT *,时间列必然存在。
    payload["updated_at"] = row["updated_at"]
    payload["submitted_at"] = row["submitted_at"]
    payload["approved_at"] = row["approved_at"]
    return payload
