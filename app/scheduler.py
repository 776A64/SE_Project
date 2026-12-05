"""后台调度器:定期过期未确认报名并标记爽约票券。"""

from __future__ import annotations

import logging
import os
import threading
from typing import Any

from flask import Flask

from app.services.checkin_service import CheckinService
from app.services.registration_service import RegistrationService

logger = logging.getLogger(__name__)

_STATE: dict[str, Any] = {"thread": None, "stop": None}
_RELOADER_ENV = "WERKZEUG_RUN_MAIN"


def _should_start(app: Flask) -> bool:
    """测试环境、显式关闭或调试重载子进程未就绪时不启动。"""
    if app.config.get("TESTING"):
        return False
    if not app.config.get("SCHEDULER_ENABLED", True):
        return False
    return not (app.debug and os.environ.get(_RELOADER_ENV) != "true")


def start_scheduler(app: Flask) -> threading.Thread | None:
    """启动后台调度线程(幂等);不应启动时返回 None。"""
    if _STATE["thread"] is not None or not _should_start(app):
        return None
    stop_event = threading.Event()
    thread = threading.Thread(
        target=_run_forever,
        args=(app, stop_event),
        name="app-scheduler",
        daemon=True,
    )
    _STATE["thread"] = thread
    _STATE["stop"] = stop_event
    thread.start()
    logger.info("调度器已启动,间隔 %s 秒", app.config.get("SCHEDULER_INTERVAL"))
    return thread


def stop_scheduler(timeout: float = 5.0) -> None:
    """通知调度线程退出并等待收尾(幂等)。"""
    stop_event = _STATE.get("stop")
    thread = _STATE.get("thread")
    if isinstance(stop_event, threading.Event):
        stop_event.set()
    if isinstance(thread, threading.Thread) and thread.is_alive():
        thread.join(timeout)
    _STATE["thread"] = None
    _STATE["stop"] = None


def _run_forever(app: Flask, stop_event: threading.Event) -> None:
    """循环执行清理任务,直到 stop_event 被置位。"""
    interval = max(1, int(app.config.get("SCHEDULER_INTERVAL", 5)))
    while not stop_event.is_set():
        _tick(app)
        stop_event.wait(interval)


def _tick(app: Flask) -> None:
    """在一个 app context 内跑一轮清理任务,异常只记日志不抛出。"""
    with app.app_context():
        try:
            expired = RegistrationService().expire_due()
            missed = CheckinService().mark_no_show()
        except Exception:  # pylint: disable=broad-except
            logger.exception("调度任务执行失败")
            return
        if expired or missed:
            logger.info("调度任务完成:过期报名 %s 条,爽约票券 %s 条", expired, missed)
