"""领域模型 dataclass 与数据库行映射。

仓储层返回 sqlite3.Row,本模块提供 from_row 供服务层转换为领域对象。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

ROLE_LABELS: dict[str, str] = {
    "PARTICIPANT": "参与者",
    "ORGANIZER": "组织者",
    "INSPECTOR": "检票人员",
    "ADMIN": "平台管理员",
}
GUEST_LABEL = "访客"
_ROLE_PRIORITY: tuple[str, ...] = ("ADMIN", "ORGANIZER", "INSPECTOR", "PARTICIPANT")


def _optional(row: Mapping[str, Any], key: str, default: Any) -> Any:
    """读取可能缺失的字段,缺失时返回默认值。"""
    try:
        return row[key]
    except (KeyError, IndexError):
        return default


@dataclass(slots=True)
class User:
    """用户账号。"""

    id: int
    username: str
    password_hash: str
    display_name: str
    phone: str | None
    created_at: str

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> User:
        """从数据库行构造用户。"""
        return cls(
            id=row["id"],
            username=row["username"],
            password_hash=row["password_hash"],
            display_name=row["display_name"],
            phone=row["phone"],
            created_at=row["created_at"],
        )


@dataclass(slots=True)
class Role:
    """角色。"""

    id: int
    code: str
    name: str

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> Role:
        """从数据库行构造角色。"""
        return cls(id=row["id"], code=row["code"], name=row["name"])


@dataclass(slots=True)
class Event:  # pylint: disable=too-many-instance-attributes
    """活动。"""

    id: int
    organizer_id: int
    title: str
    type: str
    city: str
    venue: str
    description: str
    cover_color: str
    promo_paid: int
    status: str
    reject_reason: str | None
    submitted_at: str | None
    approved_by: int | None
    approved_at: str | None
    created_at: str
    updated_at: str
    version: int

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> Event:
        """从数据库行构造活动。"""
        return cls(
            id=row["id"],
            organizer_id=row["organizer_id"],
            title=row["title"],
            type=row["type"],
            city=row["city"],
            venue=row["venue"],
            description=row["description"],
            cover_color=row["cover_color"],
            promo_paid=row["promo_paid"],
            status=row["status"],
            reject_reason=row["reject_reason"],
            submitted_at=row["submitted_at"],
            approved_by=row["approved_by"],
            approved_at=row["approved_at"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            version=row["version"],
        )


@dataclass(slots=True)
class EventSession:
    """活动场次(命名避开 Flask session)。"""

    id: int
    event_id: int
    name: str
    start_time: str
    end_time: str
    checkin_start: str
    checkin_end: str
    signup_deadline: str

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> EventSession:
        """从数据库行构造场次。"""
        return cls(
            id=row["id"],
            event_id=row["event_id"],
            name=row["name"],
            start_time=row["start_time"],
            end_time=row["end_time"],
            checkin_start=row["checkin_start"],
            checkin_end=row["checkin_end"],
            signup_deadline=row["signup_deadline"],
        )


@dataclass(slots=True)
class TicketType:
    """票种。"""

    id: int
    session_id: int
    name: str
    price_cents: int
    quota: int
    reserved: int

    @property
    def available(self) -> int:
        """返回剩余可售名额。"""
        return self.quota - self.reserved

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> TicketType:
        """从数据库行构造票种。"""
        return cls(
            id=row["id"],
            session_id=row["session_id"],
            name=row["name"],
            price_cents=row["price_cents"],
            quota=row["quota"],
            reserved=row["reserved"],
        )


@dataclass(slots=True)
class Registration:  # pylint: disable=too-many-instance-attributes
    """报名记录。"""

    id: int
    user_id: int
    event_id: int
    session_id: int
    ticket_type_id: int
    status: str
    idempotency_key: str
    created_at: str
    expires_at: str | None
    confirmed_at: str | None
    cancelled_at: str | None
    cancel_reason: str | None
    version: int

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> Registration:
        """从数据库行构造报名记录。"""
        return cls(
            id=row["id"],
            user_id=row["user_id"],
            event_id=row["event_id"],
            session_id=row["session_id"],
            ticket_type_id=row["ticket_type_id"],
            status=row["status"],
            idempotency_key=row["idempotency_key"],
            created_at=row["created_at"],
            expires_at=row["expires_at"],
            confirmed_at=row["confirmed_at"],
            cancelled_at=row["cancelled_at"],
            cancel_reason=row["cancel_reason"],
            version=row["version"],
        )


@dataclass(slots=True)
class Ticket:
    """电子票。"""

    id: int
    registration_id: int
    ticket_no: str
    qr_token: str
    status: str
    issued_at: str

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> Ticket:
        """从数据库行构造电子票。"""
        return cls(
            id=row["id"],
            registration_id=row["registration_id"],
            ticket_no=row["ticket_no"],
            qr_token=row["qr_token"],
            status=row["status"],
            issued_at=row["issued_at"],
        )


@dataclass(slots=True)
class WaitlistEntry:
    """候补记录。"""

    id: int
    user_id: int
    event_id: int
    session_id: int
    ticket_type_id: int
    status: str
    joined_at: str
    promoted_registration_id: int | None
    cancelled_at: str | None

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> WaitlistEntry:
        """从数据库行构造候补记录。"""
        return cls(
            id=row["id"],
            user_id=row["user_id"],
            event_id=row["event_id"],
            session_id=row["session_id"],
            ticket_type_id=row["ticket_type_id"],
            status=row["status"],
            joined_at=row["joined_at"],
            promoted_registration_id=row["promoted_registration_id"],
            cancelled_at=row["cancelled_at"],
        )


@dataclass(slots=True)
class Checkin:
    """核验记录。"""

    id: int
    ticket_id: int
    registration_id: int
    operator_id: int
    session_id: int
    checked_at: str
    result: str
    note: str | None

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> Checkin:
        """从数据库行构造核验记录。"""
        return cls(
            id=row["id"],
            ticket_id=row["ticket_id"],
            registration_id=row["registration_id"],
            operator_id=row["operator_id"],
            session_id=row["session_id"],
            checked_at=row["checked_at"],
            result=row["result"],
            note=row["note"],
        )


@dataclass(slots=True)
class OperationLog:  # pylint: disable=too-many-instance-attributes
    """操作日志(只追加)。"""

    id: int
    actor_id: int | None
    actor_role: str
    object_type: str
    object_id: int | None
    action: str
    before_status: str | None
    after_status: str | None
    result: str
    detail: str | None
    request_id: str | None
    ip: str | None
    created_at: str

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> OperationLog:
        """从数据库行构造操作日志。"""
        return cls(
            id=row["id"],
            actor_id=row["actor_id"],
            actor_role=row["actor_role"],
            object_type=row["object_type"],
            object_id=row["object_id"],
            action=row["action"],
            before_status=row["before_status"],
            after_status=row["after_status"],
            result=row["result"],
            detail=row["detail"],
            request_id=row["request_id"],
            ip=row["ip"],
            created_at=row["created_at"],
        )


@dataclass(slots=True)
class CheckinAssignment:
    """检票人员与场次的授权关系。"""

    user_id: int
    session_id: int

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> CheckinAssignment:
        """从数据库行构造授权关系。"""
        return cls(user_id=row["user_id"], session_id=row["session_id"])


@dataclass(slots=True)
class CurrentUser:
    """当前登录用户及其角色集合。"""

    id: int
    display_name: str
    roles: list[str] = field(default_factory=list)

    def has_role(self, code: str) -> bool:
        """判断用户是否拥有指定角色。"""
        return code in self.roles

    @property
    def role_label(self) -> str:
        """返回主要角色的中文名称,无角色时返回访客。"""
        for code in _ROLE_PRIORITY:
            if code in self.roles:
                return ROLE_LABELS[code]
        return GUEST_LABEL

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> CurrentUser:
        """从包含 id、display_name 与可选 roles 的行构造当前用户。"""
        raw_roles = _optional(row, "roles", ())
        if isinstance(raw_roles, str):
            roles = [item.strip() for item in raw_roles.split(",") if item.strip()]
        else:
            roles = [str(item) for item in raw_roles]
        return cls(id=row["id"], display_name=row["display_name"], roles=roles)

    @classmethod
    def from_user(cls, user: User, roles: Sequence[str]) -> CurrentUser:
        """由用户实体和角色列表构造当前用户。"""
        return cls(id=user.id, display_name=user.display_name, roles=list(roles))
