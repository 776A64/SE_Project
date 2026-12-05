"""应用工厂:配置、数据库、安全、蓝图、错误处理与调度器接线。"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from flask import Flask, jsonify, request

from app import api, web
from app.config import load_config
from app.db import close_db, init_db
from app.errors import AppError
from app.scheduler import start_scheduler
from app.security import register_security

logger = logging.getLogger(__name__)

INTERNAL_MESSAGE = "服务器内部错误,请稍后再试"


def register_blueprints(app: Flask) -> None:
    """注册 JSON API 与页面路由蓝图。"""
    api.register_api(app)
    web.register_web(app)

    @app.get("/favicon.ico")
    def favicon() -> tuple[str, int]:
        """静默浏览器默认图标请求,避免开发时控制台 404。"""
        return "", 204


def _wants_json() -> bool:
    """判断当前请求是否按 JSON 返回(API 前缀、Accept 或 XHR 头)。"""
    blueprint = request.blueprint or ""
    if blueprint.startswith("api") or request.path == "/api" or request.path.startswith("/api/"):
        return True
    if request.accept_mimetypes.best == "application/json":
        return True
    return request.headers.get("X-Requested-With") == "XMLHttpRequest"


def error_response(status: int, code: str, message: str, details: Any = None) -> Any:
    """按请求类型返回 JSON 错误或 error.html 错误页。"""
    if _wants_json():
        return jsonify({"error": {"code": code, "message": message, "details": details}}), status
    return web.render_error_page(status, message), status


def handle_app_error(error: AppError) -> Any:
    """业务异常:HTTP 状态取 AppError.http_status。"""
    return error_response(error.http_status, error.code, error.message, error.details)


def handle_not_found(_error: Any) -> Any:
    """404:API 返回 JSON,页面渲染错误页。"""
    return error_response(404, "NOT_FOUND", "页面或接口不存在")


def handle_method_not_allowed(_error: Any) -> Any:
    """405:API 返回 JSON,页面渲染错误页。"""
    return error_response(405, "METHOD_NOT_ALLOWED", "请求方法不被允许")


def handle_internal_error(_error: Any) -> Any:
    """500:记异常日志但不泄露堆栈。"""
    logger.exception("服务器内部错误")
    return error_response(500, "INTERNAL_ERROR", INTERNAL_MESSAGE)


def handle_unexpected(error: Exception) -> Any:
    """兜底异常:与 500 同样处理,避免泄露堆栈。"""
    logger.exception("未处理的异常: %s", error)
    return error_response(500, "INTERNAL_ERROR", INTERNAL_MESSAGE)


def register_error_handlers(app: Flask) -> None:
    """注册全局错误处理:AppError、404、405、500 与未捕获异常。"""
    app.register_error_handler(AppError, handle_app_error)
    app.register_error_handler(404, handle_not_found)
    app.register_error_handler(405, handle_method_not_allowed)
    app.register_error_handler(500, handle_internal_error)
    app.register_error_handler(Exception, handle_unexpected)


def create_app(overrides: Mapping[str, Any] | None = None) -> Flask:
    """创建 Flask 应用:配置、建库、安全、蓝图、错误处理、调度器。"""
    app = Flask(__name__, instance_relative_config=True)
    app.config.update(load_config(overrides))
    app.json.ensure_ascii = False
    init_db(app)
    register_security(app)
    register_blueprints(app)
    register_error_handlers(app)
    app.teardown_appcontext(close_db)
    start_scheduler(app)
    return app
