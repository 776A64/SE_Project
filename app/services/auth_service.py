"""认证与参与者注册服务:登录失败限流、口令校验与角色查询。"""

from __future__ import annotations

import re
import threading
import time

from app.errors import AppError, ConflictError, NotFoundError, ValidationError
from app.models import CurrentUser, User
from app.repositories import users as user_repo
from app.security import hash_password, verify_password
from app.services import audit_service
from app.services.common import Service, text_field

LOGIN_WINDOW_SECONDS = 300
LOGIN_MAX_FAILURES = 5
_PHONE_RE = re.compile(r"^1[3-9]\d{9}$")
_FAILURES: dict[str, list[float]] = {}
_FAILURES_LOCK = threading.Lock()


def _prune(moments: list[float], now_ts: float) -> list[float]:
    """丢弃窗口之外的失败时间戳。"""
    return [item for item in moments if now_ts - item < LOGIN_WINDOW_SECONDS]


def _check_attempts(username: str) -> None:
    """同一用户名 5 次/300 秒内失败则拒绝对数,返回 429。"""
    now_ts = time.monotonic()
    with _FAILURES_LOCK:
        moments = _prune(_FAILURES.get(username, []), now_ts)
        _FAILURES[username] = moments
        if len(moments) >= LOGIN_MAX_FAILURES:
            raise AppError("TOO_MANY_ATTEMPTS", "尝试次数过多,请 5 分钟后再试", 429)


def _record_failure(username: str) -> None:
    """记录一次失败尝试。"""
    now_ts = time.monotonic()
    with _FAILURES_LOCK:
        moments = _prune(_FAILURES.get(username, []), now_ts)
        moments.append(now_ts)
        _FAILURES[username] = moments


def _clear_failures(username: str) -> None:
    """登录成功后清零失败计数。"""
    with _FAILURES_LOCK:
        _FAILURES.pop(username, None)


def reset_login_attempts() -> None:
    """清空进程内失败计数(供测试与运维使用)。"""
    with _FAILURES_LOCK:
        _FAILURES.clear()


def normalize_phone(phone: str | None) -> str | None:
    """校验并归一化手机号,空值返回 None。"""
    if phone is None:
        return None
    if not isinstance(phone, str):
        raise ValidationError("手机号格式不正确")
    value = phone.strip()
    if not value:
        return None
    if not _PHONE_RE.fullmatch(value):
        raise ValidationError("手机号格式不正确,应为 11 位中国大陆号码")
    return value


def validate_password(password: str) -> str:
    """密码至少 8 位且同时包含字母和数字。"""
    if not isinstance(password, str) or len(password) < 8:
        raise ValidationError("密码至少 8 位")
    if len(password) > 128:
        raise ValidationError("密码不能超过 128 位")
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        raise ValidationError("密码需同时包含字母和数字")
    return password


def validate_username(username: str) -> str:
    """用户名 3–32 个字符且不含空白。"""
    name = text_field(username, "用户名", 3, 32)
    if any(char.isspace() for char in name):
        raise ValidationError("用户名不能包含空白字符")
    return name


class AuthService(Service):
    """登录、注册、用户与角色查询。"""

    def authenticate(self, username: str, password: str) -> User:
        """校验用户名口令;失败累计,成功清零。"""
        if not isinstance(username, str) or not username.strip():
            raise ValidationError("请输入用户名")
        if not isinstance(password, str) or not password:
            raise ValidationError("请输入密码")
        name = username.strip()
        _check_attempts(name)
        row = user_repo.get_by_username(self._db(), name)
        if row is None or not verify_password(str(row["password_hash"]), password):
            _record_failure(name)
            self._audit_login(None, name, success=False)
            raise AppError("INVALID_CREDENTIALS", "用户名或密码错误", 401)
        _clear_failures(name)
        user = User.from_row(row)
        self._audit_login(user, name, success=True)
        return user

    def _audit_login(self, user: User | None, username: str, *, success: bool) -> None:
        """记录登录成功/失败;失败时 actor 为空,便于审计页筛选异常登录。"""
        actor = None
        if user is not None:
            actor = CurrentUser(
                id=user.id,
                display_name=user.display_name,
                roles=self.roles_of(user.id),
            )
        with self._write() as conn:
            audit_service.log(
                conn,
                actor,
                "LOGIN_SUCCESS" if success else "LOGIN_FAILURE",
                "USER",
                object_id=user.id if user else None,
                result=audit_service.RESULT_SUCCESS if success else audit_service.RESULT_FAILURE,
                detail=f"用户名:{username}",
            )

    def register_participant(
        self,
        username: str,
        password: str,
        display_name: str | None = None,
        phone: str | None = None,
    ) -> User:
        """自助注册参与者账号(用户名 3–32、密码≥8 含字母数字、手机号可空)。"""
        name = validate_username(username)
        validate_password(password)
        shown = (display_name or "").strip() or name
        shown = text_field(shown, "显示名称", 1, 32)
        phone_value = normalize_phone(phone)
        with self._write() as conn:
            if user_repo.get_by_username(conn, name) is not None:
                raise ConflictError("用户名已被使用", code="USERNAME_TAKEN")
            row = user_repo.create(
                conn,
                name,
                hash_password(password),
                shown,
                phone=phone_value,
            )
            user_id = int(row["id"])
            user_repo.add_role(conn, user_id, "PARTICIPANT")
            audit_service.log(
                conn,
                None,
                "REGISTER_USER",
                "USER",
                object_id=user_id,
                after_status="ACTIVE",
                detail=f"参与者自助注册:{name}",
            )
        return User.from_row(row)

    def get_user(self, user_id: int) -> User:
        """按主键取用户,不存在返回 404。"""
        row = user_repo.get(self._db(), user_id)
        if row is None:
            raise NotFoundError("用户不存在")
        return User.from_row(row)

    def roles_of(self, user_id: int) -> list[str]:
        """返回用户角色编码列表。"""
        conn = self._db()
        if user_repo.get(conn, user_id) is None:
            raise NotFoundError("用户不存在")
        return user_repo.list_roles(conn, user_id)


__all__ = [
    "AuthService",
    "normalize_phone",
    "reset_login_attempts",
    "validate_password",
    "validate_username",
]
