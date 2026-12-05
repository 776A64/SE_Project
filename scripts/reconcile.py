"""票种 reserved 计数与有效报名明细对账。

对每个 ticket_types 行校验::

    reserved == COUNT(registrations WHERE ticket_type_id = ? AND status IN
                      ('PENDING', 'CONFIRMED', 'CHECKED_IN', 'NO_SHOW'))

有差异时输出明细并以退出码 1 结束;全部一致退出码 0。
"""

from __future__ import annotations

# pylint: disable=wrong-import-position
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import Config  # noqa: E402
from app.db import connect  # noqa: E402

_RECONCILE_QUERY = """
SELECT tt.id,
       tt.session_id,
       tt.name,
       tt.quota,
       tt.reserved,
       (
           SELECT COUNT(*) FROM registrations r
           WHERE r.ticket_type_id = tt.id
             AND r.status IN ('PENDING', 'CONFIRMED', 'CHECKED_IN', 'NO_SHOW')
       ) AS active_count
FROM ticket_types tt
ORDER BY tt.id
"""


def _print_mismatches(mismatches: list[tuple[int, int, str, int, int]]) -> None:
    """以 Markdown 表格输出不一致的票种与差异。"""
    print("| 票种 | 场次 | 名称 | reserved | 明细数 | 差异 |")
    print("| ---: | ---: | --- | ---: | ---: | ---: |")
    for ticket_type_id, session_id, name, reserved, active in mismatches:
        print(
            f"| {ticket_type_id} | {session_id} | {name} | {reserved} "
            f"| {active} | {reserved - active:+d} |"
        )


def main() -> int:
    """执行对账并返回退出码:一致 0,不一致 1,数据库缺失 2。"""
    db_path = Path(Config.DB_PATH)
    if not db_path.exists():
        print(f"数据库不存在: {db_path}")
        print("请先执行: python scripts/init_db.py")
        return 2
    connection = connect(db_path)
    try:
        rows = connection.execute(_RECONCILE_QUERY).fetchall()
    finally:
        connection.close()
    mismatches = [
        (
            int(row["id"]),
            int(row["session_id"]),
            str(row["name"]),
            int(row["reserved"]),
            int(row["active_count"]),
        )
        for row in rows
        if int(row["reserved"]) != int(row["active_count"])
    ]
    print(f"数据库: {db_path}")
    print(f"票种数量: {len(rows)}")
    if not mismatches:
        print("对账结果: 全部一致(reserved 与有效报名明细相等)。")
        return 0
    print(f"对账结果: 发现 {len(mismatches)} 处不一致")
    _print_mismatches(mismatches)
    return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
