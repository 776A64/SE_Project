"""应用配置:默认值、环境变量覆盖与配置字典构建。"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent


def _env_bool(name: str, default: bool) -> bool:
    """读取布尔型环境变量,未设置时返回默认值。"""
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    """读取整型环境变量,未设置或非法时返回默认值。"""
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


class Config:
    """Flask 应用默认配置。"""

    SECRET_KEY: str = os.environ.get("APP_SECRET_KEY", "dev-secret-key-change-me")
    DB_PATH: str = os.environ.get("APP_DB", str(BASE_DIR / "instance" / "app.db"))
    HOLD_SECONDS: int = _env_int("APP_HOLD_SECONDS", 900)
    SCHEDULER_ENABLED: bool = _env_bool("APP_SCHEDULER_ENABLED", True)
    SCHEDULER_INTERVAL: int = _env_int("APP_SCHEDULER_INTERVAL", 5)
    PAGE_SIZE: int = _env_int("APP_PAGE_SIZE", 12)
    API_PAGE_SIZE: int = 20
    MAX_PAGE_SIZE: int = 100
    SESSION_COOKIE_SAMESITE: str = "Lax"
    SESSION_COOKIE_HTTPONLY: bool = True
    TESTING: bool = False


def load_config(overrides: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """返回配置字典,并用覆盖项替换默认值。"""
    values = {name: getattr(Config, name) for name in dir(Config) if name.isupper()}
    if overrides:
        values.update(overrides)
    return values
