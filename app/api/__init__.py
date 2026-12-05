"""JSON API 蓝图:统一注册、成功信封与请求体解析工具。"""

# 子模块反向引用本模块的 json_body/ok 等工具,注册函数里用延迟导入打破循环,
# pylint 仍会把它判为循环依赖,这里显式放行。
# pylint: disable=cyclic-import

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from flask import Blueprint, Flask, Response, jsonify, request

from app.errors import ValidationError

api_bp = Blueprint("api", __name__, url_prefix="/api")
_STATE: dict[str, bool] = {"ready": False}


def ok(payload: Any = None, status: int = 200) -> tuple[Response, int]:
    """以 {"data": ...} 统一信封返回成功响应。"""
    return jsonify({"data": payload}), status


def json_body() -> dict[str, Any]:
    """读取并校验 JSON 请求体,必须是对象。"""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ValidationError("请求体必须是 JSON 对象")
    return payload


def optional_body() -> dict[str, Any]:
    """读取可选 JSON 请求体,缺失或不是对象时返回空字典。"""
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else {}


def require_int(payload: Mapping[str, Any], field: str) -> int:
    """从请求体读取必填整数字段,缺失或非法时报 400。"""
    value = payload.get(field)
    if value is None or value == "":
        raise ValidationError(f"缺少字段: {field}")
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"字段 {field} 必须是整数") from exc


def optional_int(payload: Mapping[str, Any], field: str) -> int | None:
    """从请求体读取可选整数字段。"""
    value = payload.get(field)
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"字段 {field} 必须是整数") from exc


def register_api(app: Flask) -> None:
    """注册 API 蓝图与各子模块路由(重复调用安全)。"""
    if "api" in app.blueprints:
        return
    if not _STATE["ready"]:
        # pylint: disable=import-outside-toplevel
        # 延迟导入:子模块要反向引用 api_bp,放在顶层会形成循环导入。
        from app.api import admin, auth, checkin, events, misc, registrations

        for blueprint in (
            auth.auth_bp,
            events.event_bp,
            registrations.reg_bp,
            checkin.checkin_bp,
            misc.misc_bp,
            admin.admin_bp,
        ):
            api_bp.register_blueprint(blueprint)
        _STATE["ready"] = True
    app.register_blueprint(api_bp)
