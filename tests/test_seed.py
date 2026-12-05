"""演示种子脚本 ``scripts.seed_demo`` 的验收测试。

覆盖 DEMO_DATA 的硬性条款:14 个活动与六种状态、账号角色、活动 8 售罄与候补、
alice 的预留倒计时、票号、活动 14 核销率、核验时间窗、检票授权、操作日志、
对账结果以及 ``--reset`` 的幂等性。
"""

from __future__ import annotations

import re
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.security import verify_password
from scripts import seed_demo

REQUIRED_ACTIONS = frozenset(
    {
        "LOGIN_SUCCESS",
        "LOGIN_FAILURE",
        "EVENT_CREATE",
        "EVENT_SUBMIT",
        "EVENT_APPROVE",
        "EVENT_REJECT",
        "EVENT_CANCEL",
        "REGISTRATION_CREATE",
        "REGISTRATION_CONFIRM",
        "REGISTRATION_CANCEL",
        "WAITLIST_JOIN",
        "WAITLIST_PROMOTE",
        "CHECKIN_OK",
        "CHECKIN_FAIL",
        "EXPORT_CSV",
    }
)


@pytest.fixture(scope="module")
def seeded(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict]:
    """整模块只灌一次种子数据,避免重复哈希口令拖慢测试。"""
    db_path = tmp_path_factory.mktemp("seed") / "seed.db"
    return db_path, seed_demo.seed(True, db_path)


@pytest.fixture(scope="module")
def conn(seeded: tuple[Path, dict]) -> sqlite3.Connection:
    """以只读方式打开种子数据库。"""
    connection = sqlite3.connect(seeded[0])
    connection.row_factory = sqlite3.Row
    yield connection
    connection.close()


def rows(conn: sqlite3.Connection, sql: str, *params: object) -> list[sqlite3.Row]:
    """执行查询并返回全部行。"""
    return list(conn.execute(sql, params))


def scalar(conn: sqlite3.Connection, sql: str, *params: object) -> object:
    """执行查询并返回第一行第一列。"""
    row = conn.execute(sql, params).fetchone()
    return None if row is None else row[0]


def test_event_roster_has_six_states(conn: sqlite3.Connection) -> None:
    """14 个活动,六种状态齐全且数量符合演示规格。"""
    counts = {
        str(row["status"]): int(row["n"])
        for row in rows(conn, "SELECT status, COUNT(*) AS n FROM events GROUP BY status")
    }
    assert scalar(conn, "SELECT COUNT(*) FROM events") == 14
    assert counts == {
        "PUBLISHED": 8,
        "PENDING_REVIEW": 2,
        "DRAFT": 1,
        "REJECTED": 1,
        "CANCELLED": 1,
        "FINISHED": 1,
    }
    assert scalar(conn, "SELECT COUNT(*) FROM sessions") == 16
    assert scalar(conn, "SELECT COUNT(*) FROM ticket_types") == 23


def test_accounts_and_roles(conn: sqlite3.Connection) -> None:
    """账号、角色组合与口令哈希均按规格写入。"""
    roles: dict[str, set[str]] = {}
    for row in rows(
        conn,
        "SELECT u.username AS username, r.code AS code FROM users u "
        "JOIN user_roles ur ON ur.user_id = u.id JOIN roles r ON r.id = ur.role_id",
    ):
        roles.setdefault(str(row["username"]), set()).add(str(row["code"]))
    assert len(roles) == 14
    assert roles["admin"] == {"ADMIN"}
    assert roles["org"] == {"ORGANIZER", "PARTICIPANT"}
    assert roles["org2"] == {"ORGANIZER"}
    assert roles["staff01"] == {"INSPECTOR"}
    assert roles["staff02"] == {"INSPECTOR"}
    for name in ("alice", "bob", "carol"):
        assert roles[name] == {"PARTICIPANT"}
    for index in range(1, 7):
        assert roles[f"demo{index:02d}"] == {"PARTICIPANT"}
    password_hash = str(
        scalar(conn, "SELECT password_hash FROM users WHERE username = 'alice'")
    )
    assert password_hash.startswith("pbkdf2:sha256")
    assert verify_password(password_hash, "Alice12345")


def test_event8_is_sold_out_with_two_waiting(conn: sqlite3.Connection) -> None:
    """活动 8 两类票全部售罄,reserved 等于有效报名数,bob/carol 候补第 1、2 位。"""
    types = rows(
        conn,
        "SELECT tt.id, tt.name, tt.quota, tt.reserved FROM ticket_types tt "
        "JOIN sessions s ON s.id = tt.session_id WHERE s.event_id = 8 ORDER BY tt.id",
    )
    assert [(str(row["name"]), int(row["quota"])) for row in types] == [
        ("吧台", 4),
        ("卡座", 2),
    ]
    for row in types:
        occupied = scalar(
            conn,
            "SELECT COUNT(*) FROM registrations WHERE ticket_type_id = ? "
            "AND status IN ('PENDING', 'CONFIRMED', 'CHECKED_IN', 'NO_SHOW')",
            int(row["id"]),
        )
        assert int(row["reserved"]) == int(row["quota"]) == int(occupied)
    waiting = rows(
        conn,
        "SELECT u.username AS username, w.status AS status FROM waitlist w "
        "JOIN users u ON u.id = w.user_id WHERE w.event_id = 8 "
        "AND w.status = 'WAITING' ORDER BY w.joined_at, w.id",
    )
    assert [str(row["username"]) for row in waiting] == ["bob", "carol"]
    assert scalar(conn, "SELECT COUNT(*) FROM waitlist WHERE status = 'WAITING'") == 2


def test_alice_pending_expires_within_fifteen_minutes(conn: sqlite3.Connection) -> None:
    """alice 在活动 5 的 PENDING 报名剩余时间落在 (0, 15] 分钟内。"""
    row = conn.execute(
        "SELECT r.status, r.expires_at FROM registrations r "
        "JOIN users u ON u.id = r.user_id WHERE u.username = 'alice' AND r.event_id = 5"
    ).fetchone()
    assert row is not None
    assert str(row["status"]) == "PENDING"
    expires_at = datetime.strptime(str(row["expires_at"]), "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=UTC
    )
    remaining = (expires_at - datetime.now(UTC)).total_seconds()
    assert 0 < remaining <= 15 * 60


def test_alice_registration_states(conn: sqlite3.Connection) -> None:
    """alice 的五条报名分别为 PENDING / CHECKED_IN / CANCELLED / CONFIRMED。"""
    states = {
        int(row["event_id"]): str(row["status"])
        for row in rows(
            conn,
            "SELECT r.event_id, r.status FROM registrations r "
            "JOIN users u ON u.id = r.user_id WHERE u.username = 'alice'",
        )
    }
    assert states == {
        1: "CONFIRMED",
        5: "PENDING",
        7: "CHECKED_IN",
        8: "CANCELLED",
        13: "CANCELLED",
    }
    assert scalar(
        conn,
        "SELECT COUNT(*) FROM registrations r JOIN users u ON u.id = r.user_id "
        "WHERE u.username = 'bob' AND r.event_id = 14 AND r.status = 'NO_SHOW'",
    ) == 1


def test_tickets_use_sequential_numbers(conn: sqlite3.Connection) -> None:
    """票号从 T-1001 起连续,状态与报名状态一致。"""
    numbers = [
        str(row["ticket_no"])
        for row in rows(conn, "SELECT ticket_no FROM tickets ORDER BY ticket_no")
    ]
    assert numbers == [f"T-{1001 + index}" for index in range(len(numbers))]
    assert len(numbers) == 20
    mismatch = scalar(
        conn,
        "SELECT COUNT(*) FROM tickets t JOIN registrations r "
        "ON r.id = t.registration_id WHERE NOT ("
        "(r.status = 'CHECKED_IN' AND t.status = 'USED') OR "
        "(r.status = 'CANCELLED' AND t.status = 'VOID') OR "
        "(r.status IN ('PENDING', 'CONFIRMED', 'NO_SHOW') AND t.status = 'VALID'))",
    )
    assert mismatch == 0


def test_event14_checkin_rate(conn: sqlite3.Connection) -> None:
    """活动 14 有 5 条已核销、1 条爽约,核销率为 5/6。"""
    statuses = {
        str(row["status"]): int(row["n"])
        for row in rows(
            conn,
            "SELECT status, COUNT(*) AS n FROM registrations WHERE event_id = 14 "
            "GROUP BY status",
        )
    }
    assert statuses == {"CHECKED_IN": 5, "NO_SHOW": 1}
    assert scalar(
        conn,
        "SELECT COUNT(*) FROM checkins c JOIN registrations r ON r.id = c.registration_id "
        "WHERE r.event_id = 14 AND c.result = 'OK'",
    ) == 5
    checked, total = seed_demo._checkin_rate(conn, 14)  # pylint: disable=protected-access
    assert (checked, total) == (5, 6)


def test_checkins_happen_inside_window(conn: sqlite3.Connection) -> None:
    """六条核验记录均为 OK,且时间落在对应场次的检票窗内。"""
    bad = scalar(
        conn,
        "SELECT COUNT(*) FROM checkins c JOIN sessions s ON s.id = c.session_id "
        "WHERE c.result <> 'OK' OR c.checked_at < s.checkin_start "
        "OR c.checked_at > s.checkin_end",
    )
    assert bad == 0
    assert scalar(conn, "SELECT COUNT(*) FROM checkins") == 6
    assert scalar(conn, "SELECT COUNT(*) FROM tickets WHERE status = 'USED'") == 6


def test_checkin_assignments(conn: sqlite3.Connection) -> None:
    """staff01 负责活动 1/5/7/14 全部场次,staff02 负责 1/8/14。"""
    assigned: dict[str, set[int]] = {}
    for row in rows(
        conn,
        "SELECT u.username AS username, s.event_id AS event_id FROM checkin_assignments ca "
        "JOIN users u ON u.id = ca.user_id JOIN sessions s ON s.id = ca.session_id",
    ):
        assigned.setdefault(str(row["username"]), set()).add(int(row["event_id"]))
    assert assigned["staff01"] == {1, 5, 7, 14}
    assert assigned["staff02"] == {1, 8, 14}
    assert scalar(
        conn,
        "SELECT COUNT(*) FROM checkin_assignments ca JOIN users u ON u.id = ca.user_id "
        "JOIN sessions s ON s.id = ca.session_id WHERE u.username = 'staff01' "
        "AND s.event_id = 7",
    ) == 2


def test_operation_logs_cover_required_actions(conn: sqlite3.Connection) -> None:
    """日志不少于 40 条,15 种动作齐全,含失败样本,时间落在最近 7 天且字段完整。"""
    total = int(scalar(conn, "SELECT COUNT(*) FROM operation_logs"))
    assert total >= 40
    actions = {
        str(row["action"]) for row in rows(conn, "SELECT DISTINCT action FROM operation_logs")
    }
    assert REQUIRED_ACTIONS.issubset(actions)
    assert int(scalar(conn, "SELECT COUNT(*) FROM operation_logs WHERE result = 'FAILURE'")) >= 2
    assert int(scalar(conn, "SELECT COUNT(*) FROM operation_logs WHERE actor_id IS NULL")) == 0
    assert int(
        scalar(
            conn,
            "SELECT COUNT(*) FROM operation_logs WHERE object_type IS NULL OR object_type = '' "
            "OR object_id IS NULL OR action = '' OR detail = '' OR ip = ''",
        )
    ) == 0
    oldest = datetime.strptime(
        str(scalar(conn, "SELECT MIN(created_at) FROM operation_logs")), "%Y-%m-%dT%H:%M:%SZ"
    ).replace(tzinfo=UTC)
    assert datetime.now(UTC) - oldest <= timedelta(days=7, minutes=1)


def test_login_page_demo_credentials_match_seed(conn: sqlite3.Connection) -> None:
    """登录页“点击自动填入”的账号密码必须与种子数据一致,防止前端常量过期。"""
    source = (Path(__file__).resolve().parents[1] / "app/static/js/auth.js").read_text(
        encoding="utf-8"
    )
    pairs = re.findall(r'\{ username: "([^"]+)", password: "([^"]+)"', source)
    assert {name for name, _ in pairs} == {"alice", "org", "staff01", "admin"}
    for username, password in pairs:
        row = conn.execute(
            "SELECT password_hash FROM users WHERE username = ?", (username,)
        ).fetchone()
        assert row is not None, f"演示账号 {username} 不存在"
        assert verify_password(str(row["password_hash"]), password), f"{username} 密码不匹配"


def test_reserved_matches_registrations(conn: sqlite3.Connection) -> None:
    """每个票种的 reserved 与有效报名数一致,对账函数返回空差异。"""
    assert seed_demo._reconcile(conn) == []  # pylint: disable=protected-access


def test_reset_is_idempotent_and_refuses_non_reset(tmp_path: Path) -> None:
    """重复 --reset 得到同一份数据;不带 --reset 时拒绝并返回退出码 2。"""
    db_path = tmp_path / "idem.db"
    first = seed_demo.seed(True, db_path)
    assert seed_demo.main(["--reset", "--db", str(db_path)]) == 0
    with sqlite3.connect(db_path) as check:
        assert check.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 14
        assert check.execute("SELECT COUNT(*) FROM registrations").fetchone()[0] == 22
    assert seed_demo.main(["--db", str(db_path)]) == 2
    with pytest.raises(seed_demo.SeedRefusedError):
        seed_demo.seed(False, db_path)
    assert first["counts"]["registrations"] == 22
