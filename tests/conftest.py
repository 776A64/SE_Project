"""pytest 公共夹具:临时数据库、应用与连接。"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from flask import Flask
from flask.testing import FlaskClient

from app import create_app
from app.db import connect, init_schema


@pytest.fixture()
def app(tmp_path: Path) -> Iterator[Flask]:
    """创建使用临时数据库、关闭调度器的测试应用。"""
    application = create_app(
        {
            "TESTING": True,
            "SCHEDULER_ENABLED": False,
            "DB_PATH": str(tmp_path / "test.db"),
        }
    )
    yield application


@pytest.fixture()
def conn(app: Flask) -> Iterator[sqlite3.Connection]:
    """创建指向测试数据库的独立连接,并确保结构已初始化。"""
    connection = connect(app.config["DB_PATH"])
    init_schema(connection)
    yield connection
    connection.close()


@pytest.fixture()
def client(app: Flask) -> FlaskClient:
    """返回 Flask 测试客户端(蓝图在应用工厂中注册)。"""
    return app.test_client()
