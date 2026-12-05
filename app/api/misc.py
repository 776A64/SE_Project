"""杂项接口:健康检查。"""

from __future__ import annotations

from typing import Any

from flask import Blueprint

from app.api import ok
from app.clock import iso_now
from app.services.query_service import QueryService

misc_bp = Blueprint("api_misc", __name__)


@misc_bp.get("/health")
def health() -> Any:
    """健康检查:能完成一次只读检索即视为服务正常。"""
    page = QueryService().search({"page": 1, "page_size": 1})
    return ok({"status": "ok", "now": iso_now(), "events": int(page["total"])})
