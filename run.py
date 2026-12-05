"""开发服务器入口:创建 Flask 应用并在本机端口启动。

用法::

    python run.py
    PORT=5002 python run.py
"""

from __future__ import annotations

import os

from app import create_app

HOST = "127.0.0.1"
DEFAULT_PORT = 5001
DEMO_ACCOUNTS: tuple[tuple[str, str, str], ...] = (
    ("admin", "Admin12345", "平台管理员 / ADMIN"),
    ("org", "Org123456", "拾光文化 / ORGANIZER"),
    ("org2", "Org123456", "城市之声 / ORGANIZER"),
    ("alice", "Alice12345", "林小满 / PARTICIPANT"),
    ("bob", "Bob12345", "陈默 / PARTICIPANT"),
    ("carol", "Carol12345", "周雨 / PARTICIPANT"),
    ("staff01", "Staff12345", "检票员小赵 / INSPECTOR"),
    ("staff02", "Staff12345", "检票员小钱 / INSPECTOR"),
)


def main() -> None:
    """创建应用、打印访问地址与演示账号后启动服务。"""
    port = int(os.environ.get("PORT", str(DEFAULT_PORT)))
    application = create_app()
    print(f"访问地址: http://{HOST}:{port}")
    print("演示账号(见 docs/lab3/DEMO_DATA.md):")
    for username, password, note in DEMO_ACCOUNTS:
        print(f"  {username:<8} {password:<12} {note}")
    print("首次运行请先执行: python scripts/init_db.py && python scripts/seed_demo.py")
    application.run(host=HOST, port=port, debug=False)


if __name__ == "__main__":
    main()
