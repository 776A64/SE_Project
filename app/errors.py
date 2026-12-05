"""领域异常与统一错误结构。"""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """应用异常基类,携带错误码、HTTP 状态与可选详情。"""

    def __init__(
        self,
        code: str,
        message: str,
        http_status: int = 400,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.details = details

    def to_dict(self) -> dict[str, Any]:
        """返回可 JSON 序列化的错误结构。"""
        return {"code": self.code, "message": self.message, "details": self.details}

    def __str__(self) -> str:
        """返回错误消息文本。"""
        return self.message


class ValidationError(AppError):
    """输入校验失败(400 VALIDATION_ERROR)。"""

    def __init__(self, message: str, details: Any = None) -> None:
        super().__init__("VALIDATION_ERROR", message, 400, details)


class AuthError(AppError):
    """未登录或身份无效(401 UNAUTHORIZED)。"""

    def __init__(self, message: str = "请先登录", details: Any = None) -> None:
        super().__init__("UNAUTHORIZED", message, 401, details)


class ForbiddenError(AppError):
    """角色或数据归属不满足要求(403 FORBIDDEN)。"""

    def __init__(self, message: str = "无权执行该操作", details: Any = None) -> None:
        super().__init__("FORBIDDEN", message, 403, details)


class NotFoundError(AppError):
    """目标资源不存在(404 NOT_FOUND)。"""

    def __init__(self, message: str = "资源不存在", details: Any = None) -> None:
        super().__init__("NOT_FOUND", message, 404, details)


class ConflictError(AppError):
    """通用状态冲突(409 CONFLICT),可自定义错误码。"""

    def __init__(
        self,
        message: str,
        code: str = "CONFLICT",
        details: Any = None,
    ) -> None:
        super().__init__(code, message, 409, details)


class SoldOutError(ConflictError):
    """名额已满(409 SOLD_OUT)。"""

    def __init__(self, message: str = "名额不足", details: Any = None) -> None:
        super().__init__(message, code="SOLD_OUT", details=details)


class StateConflictError(ConflictError):
    """状态机或乐观锁冲突(409 STATE_CONFLICT)。"""

    def __init__(self, message: str = "状态冲突,请刷新后重试", details: Any = None) -> None:
        super().__init__(message, code="STATE_CONFLICT", details=details)


class DeadlinePassedError(ConflictError):
    """报名截止或预留过期(409 DEADLINE_PASSED)。"""

    def __init__(self, message: str = "已超过截止时间", details: Any = None) -> None:
        super().__init__(message, code="DEADLINE_PASSED", details=details)
