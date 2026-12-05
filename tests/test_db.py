"""数据库连接、事务与初始化的测试。"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest

from app import db
from app.clock import iso_now


def _table_names(conn: sqlite3.Connection) -> set[str]:
    """返回数据库中的用户表名集合。"""
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return {str(row["name"]) for row in rows}


def test_init_schema_is_idempotent(conn: sqlite3.Connection) -> None:
    """重复执行 schema.sql 不应报错,表与索引保持唯一。"""
    db.init_schema(conn)
    db.init_schema(conn)
    names = _table_names(conn)
    expected = {
        "users",
        "roles",
        "user_roles",
        "events",
        "sessions",
        "ticket_types",
        "registrations",
        "tickets",
        "waitlist",
        "checkins",
        "checkin_assignments",
        "operation_logs",
    }
    assert expected <= names
    indexes = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'index' AND name LIKE 'ux_%'"
    ).fetchall()
    assert {row["name"] for row in indexes} == {"ux_reg_active", "ux_wait_active"}


def test_role_seeds(conn: sqlite3.Connection) -> None:
    """初始化后应存在四条角色及其中文名称。"""
    rows = conn.execute("SELECT code, name FROM roles ORDER BY code").fetchall()
    assert [(row["code"], row["name"]) for row in rows] == sorted(db.ROLE_SEEDS)
    assert len(rows) == 4


def test_connect_pragmas(tmp_path: Path) -> None:
    """连接应启用外键、WAL 与忙等待。"""
    connection = db.connect(tmp_path / "pragmas.db")
    try:
        assert connection.row_factory is sqlite3.Row
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert connection.execute("PRAGMA busy_timeout").fetchone()[0] == 15000
    finally:
        connection.close()


def test_transaction_commit(conn: sqlite3.Connection) -> None:
    """事务正常结束时应提交写入。"""
    with db.transaction(conn=conn) as active:
        active.execute(
            "INSERT INTO users (username, password_hash, display_name, created_at) "
            "VALUES (?, ?, ?, ?)",
            ("commit-user", "hash", "提交用户", iso_now()),
        )
    row = conn.execute(
        "SELECT display_name FROM users WHERE username = ?",
        ("commit-user",),
    ).fetchone()
    assert row is not None
    assert row["display_name"] == "提交用户"


def test_transaction_rollback(conn: sqlite3.Connection) -> None:
    """事务体抛出异常时应回滚。"""
    with pytest.raises(RuntimeError), db.transaction(conn=conn) as active:
        active.execute(
            "INSERT INTO users (username, password_hash, display_name, created_at) "
            "VALUES (?, ?, ?, ?)",
            ("rollback-user", "hash", "回滚用户", iso_now()),
        )
        raise RuntimeError("boom")
    row = conn.execute(
        "SELECT 1 FROM users WHERE username = ?",
        ("rollback-user",),
    ).fetchone()
    assert row is None


def _insert_user(conn: sqlite3.Connection, username: str) -> None:
    """插入一条最小用户记录。"""
    conn.execute(
        "INSERT INTO users (username, password_hash, display_name, created_at) "
        "VALUES (?, ?, ?, ?)",
        (username, "hash", username, iso_now()),
    )


def test_nested_transaction_rolls_back_with_outer(conn: sqlite3.Connection) -> None:
    """外层回滚时,内层已释放的保存点写入也应回滚。"""
    with pytest.raises(RuntimeError), db.transaction(conn=conn) as outer:
        _insert_user(outer, "nested-outer")
        with db.transaction(conn=conn) as inner:
            _insert_user(inner, "nested-inner")
        assert conn.in_transaction is True
        raise RuntimeError("outer boom")
    assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0


def test_nested_transaction_inner_failure_keeps_outer(conn: sqlite3.Connection) -> None:
    """内层异常只回滚保存点,外层捕获后可继续提交。"""
    with db.transaction(conn=conn) as outer:
        _insert_user(outer, "kept")
        with pytest.raises(ValueError), db.transaction(conn=conn) as inner:
            _insert_user(inner, "discarded")
            raise ValueError("inner boom")
        _insert_user(outer, "after")
    names = {row["username"] for row in conn.execute("SELECT username FROM users")}
    assert names == {"kept", "after"}


def test_nested_transaction_two_levels(conn: sqlite3.Connection) -> None:
    """两层嵌套保存点均可正常提交。"""
    with db.transaction(conn=conn):
        _insert_user(conn, "level-1")
        with db.transaction(conn=conn):
            _insert_user(conn, "level-2")
        assert conn.in_transaction is True
    assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 2


class _FlakyConnection:
    """首次执行抛出锁错误的伪连接,用于验证退避重试。"""

    def __init__(self, message: str = "database is locked") -> None:
        self.message = message
        self.calls = 0
        self.executed: list[str] = []
        self.committed = False
        self.rolled_back = False
        self.in_transaction = False

    def execute(self, sql: str, *args: Any) -> _FlakyConnection:
        """记录 SQL;首次调用抛出 OperationalError。"""
        del args
        self.calls += 1
        if self.calls == 1:
            raise sqlite3.OperationalError(self.message)
        self.executed.append(sql)
        if sql.startswith("BEGIN"):
            self.in_transaction = True
        return self

    def commit(self) -> None:
        """记录提交。"""
        self.committed = True
        self.in_transaction = False

    def rollback(self) -> None:
        """记录回滚。"""
        self.rolled_back = True
        self.in_transaction = False


def test_transaction_retries_locked(monkeypatch: pytest.MonkeyPatch) -> None:
    """BEGIN 遇到 locked 时应退避后重试,而不是直接失败。"""
    fake = _FlakyConnection()
    monkeypatch.setattr(db.time, "sleep", lambda seconds: None)
    with db.transaction(conn=fake) as active:  # type: ignore[arg-type]
        assert active is fake
    assert fake.calls == 2
    assert fake.executed == ["BEGIN IMMEDIATE"]
    assert fake.committed is True
    assert fake.rolled_back is False


def test_transaction_does_not_retry_other_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """非锁类 OperationalError 不应重试。"""
    fake = _FlakyConnection("no such table: users")
    monkeypatch.setattr(db.time, "sleep", lambda seconds: None)
    with pytest.raises(sqlite3.OperationalError, match="no such table"), db.transaction(
        conn=fake  # type: ignore[arg-type]
    ):
        pass
    assert fake.calls == 1


def test_transaction_retry_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """连续锁错误超过重试次数后应抛出。

    等待时间被 monkeypatch 掉,但断言总耗时仍可确认退避序列长度。
    """
    fake = _FlakyConnection()
    fake.execute = lambda sql, *args: _always_locked(fake)  # type: ignore[method-assign]
    monkeypatch.setattr(db.time, "sleep", lambda seconds: None)
    started = time.monotonic()
    with pytest.raises(sqlite3.OperationalError, match="locked"), db.transaction(
        conn=fake  # type: ignore[arg-type]
    ):
        pass
    assert fake.calls == len(db.RETRY_DELAYS) + 1
    assert time.monotonic() - started < 5


def _always_locked(fake: _FlakyConnection) -> _FlakyConnection:
    """始终抛出锁错误。"""
    fake.calls += 1
    raise sqlite3.OperationalError("database is locked")


def test_get_db_lifecycle(app: Any) -> None:
    """应用上下文中 get_db 惰性创建且 teardown 后关闭。"""
    with app.app_context():
        first = db.get_db()
        assert db.get_db() is first
    with app.app_context():
        second = db.get_db()
        assert second is not first
    second.close()
