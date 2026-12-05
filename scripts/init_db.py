"""初始化 SQLite 数据库:建表并写入角色种子,可重复执行。

用法::

    python -m scripts.init_db
    python scripts/init_db.py
"""

from __future__ import annotations

# pylint: disable=wrong-import-position
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import Config  # noqa: E402
from app.db import connect, init_schema  # noqa: E402

_TABLE_QUERY = (
    "SELECT name FROM sqlite_master "
    "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
)
_ROLE_QUERY = "SELECT code, name FROM roles ORDER BY code"


def _print_summary(connection: sqlite3.Connection, db_path: Path) -> None:
    """打印数据库路径、数据表数量与角色种子。"""
    tables = connection.execute(_TABLE_QUERY).fetchall()
    roles = connection.execute(_ROLE_QUERY).fetchall()
    print(f"数据库文件: {db_path}")
    print(f"数据表数量: {len(tables)}")
    print("数据表: " + ", ".join(str(row["name"]) for row in tables))
    print(f"角色种子: {len(roles)} 条")
    for row in roles:
        print(f"  - {row['code']}: {row['name']}")


def main() -> int:
    """创建 instance 目录、初始化 schema 并输出摘要,返回退出码 0。"""
    db_path = Path(Config.DB_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    (ROOT / "instance").mkdir(parents=True, exist_ok=True)
    connection = connect(db_path)
    try:
        init_schema(connection)
        _print_summary(connection, db_path)
    finally:
        connection.close()
    print("初始化完成(幂等,可重复执行)。")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
