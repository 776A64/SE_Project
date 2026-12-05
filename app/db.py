"""SQLite 连接管理、事务控制与数据库初始化。"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from itertools import count
from pathlib import Path

from flask import Flask, current_app, g

BASE_DIR = Path(__file__).resolve().parent.parent
SCHEMA_PATH = BASE_DIR / "schema.sql"
RETRY_DELAYS: tuple[float, ...] = (0.05, 0.1, 0.2, 0.4, 0.8)
BUSY_TIMEOUT_MS = 15000
_SAVEPOINT_IDS = count(1)
ROLE_SEEDS: tuple[tuple[str, str], ...] = (
    ("PARTICIPANT", "参与者"),
    ("ORGANIZER", "组织者"),
    ("INSPECTOR", "检票人员"),
    ("ADMIN", "平台管理员"),
)


def connect(db_path: str | Path) -> sqlite3.Connection:
    """建立 SQLite 连接并设置行工厂、外键、WAL 与忙等待。"""
    connection = sqlite3.connect(str(db_path), timeout=15.0, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    return connection


def get_db() -> sqlite3.Connection:
    """返回当前应用上下文的数据库连接,不存在时惰性创建。"""
    connection = g.get("db_connection")
    if connection is None:
        connection = connect(current_app.config["DB_PATH"])
        g.db_connection = connection
    return connection


def close_db(exc: BaseException | None = None) -> None:
    """关闭当前应用上下文的数据库连接(由 teardown 调用)。"""
    del exc
    connection = g.pop("db_connection", None)
    if connection is not None:
        connection.close()


def _is_lock_error(exc: sqlite3.OperationalError) -> bool:
    """判断 OperationalError 是否属于锁竞争。"""
    message = str(exc).lower()
    return "locked" in message or "busy" in message


def _begin(connection: sqlite3.Connection, immediate: bool) -> None:
    """开启事务;锁竞争时按指数退避重试,最多重试 5 次。"""
    statement = "BEGIN IMMEDIATE" if immediate else "BEGIN"
    attempt = 0
    while True:
        try:
            connection.execute(statement)
            return
        except sqlite3.OperationalError as exc:
            if not _is_lock_error(exc) or attempt >= len(RETRY_DELAYS):
                raise
            time.sleep(RETRY_DELAYS[attempt])
            attempt += 1


@contextmanager
def transaction(
    immediate: bool = True,
    conn: sqlite3.Connection | None = None,
) -> Iterator[sqlite3.Connection]:
    """开启事务:外层用 BEGIN/COMMIT,嵌套时用保存点;锁冲突退避重试。"""
    connection = conn if conn is not None else get_db()
    if connection.in_transaction:
        name = f"sp_{next(_SAVEPOINT_IDS)}"
        connection.execute(f"SAVEPOINT {name}")
        try:
            yield connection
        except BaseException:
            connection.execute(f"ROLLBACK TO SAVEPOINT {name}")
            connection.execute(f"RELEASE SAVEPOINT {name}")
            raise
        connection.execute(f"RELEASE SAVEPOINT {name}")
        return
    _begin(connection, immediate)
    completed = False
    try:
        yield connection
        connection.commit()
        completed = True
    finally:
        if not completed:
            connection.rollback()


def init_schema(
    conn: sqlite3.Connection,
    schema_path: str | Path | None = None,
) -> None:
    """执行 schema.sql 建表并写入四条角色种子数据,可重复执行。"""
    path = Path(schema_path) if schema_path is not None else SCHEMA_PATH
    conn.executescript(path.read_text(encoding="utf-8"))
    conn.executemany(
        "INSERT OR IGNORE INTO roles (code, name) VALUES (?, ?)",
        ROLE_SEEDS,
    )
    conn.commit()


def init_db(app: Flask) -> None:
    """创建实例目录与数据库文件并初始化结构。"""
    db_path = Path(app.config["DB_PATH"])
    db_path.parent.mkdir(parents=True, exist_ok=True)
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    connection = connect(db_path)
    try:
        init_schema(connection)
    finally:
        connection.close()
