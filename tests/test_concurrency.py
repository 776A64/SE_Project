"""并发测试:多连接争抢最后一个名额,只允许一个成功。"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

from service_helpers import T0, make_user, publish_event

from app import db
from app.errors import ConflictError, SoldOutError
from app.repositories import events as event_repo
from app.repositories import registrations as reg_repo
from app.services.registration_service import RegistrationService


def test_last_ticket_only_one_winner(app, conn) -> None:
    """8 个线程各建连接抢 1 个名额:成功 1、其余 409、reserved==quota。"""
    organizer = make_user(conn, "org_race", "ORGANIZER")
    admin = make_user(conn, "admin_race", "ADMIN")
    _, session_id, ticket_type_id = publish_event(conn, organizer, admin, quota=1)
    racers = [make_user(conn, f"racer_{index}") for index in range(8)]
    db_path = app.config["DB_PATH"]
    barrier = threading.Barrier(len(racers))

    def attempt(racer) -> str:
        connection = db.connect(db_path)
        try:
            barrier.wait(timeout=10)
            service = RegistrationService(connection)
            service.create(racer, session_id, ticket_type_id, f"race-{racer.id}", now=T0)
            return "ok"
        except SoldOutError:
            return "sold_out"
        except ConflictError:
            return "conflict"
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=len(racers)) as pool:
        outcomes = list(pool.map(attempt, racers))

    assert outcomes.count("ok") == 1
    assert outcomes.count("sold_out") + outcomes.count("conflict") == len(racers) - 1
    assert int(event_repo.get_ticket_type(conn, ticket_type_id)["reserved"]) == 1
    assert reg_repo.count_occupied(conn, ticket_type_id) == 1


def test_hundred_racers_three_rounds(app, conn) -> None:
    """100 个并发请求争抢 1 个名额,重复 3 轮,每轮成功数必须为 1。"""
    organizer = make_user(conn, "org_stress", "ORGANIZER")
    admin = make_user(conn, "admin_stress", "ADMIN")
    racers = [make_user(conn, f"stress_{index}") for index in range(100)]
    db_path = app.config["DB_PATH"]
    for round_index in range(3):
        _, session_id, ticket_type_id = publish_event(conn, organizer, admin, quota=1)
        barrier = threading.Barrier(len(racers))

        def attempt(
            racer,
            barrier=barrier,
            session_id=session_id,
            ticket_type_id=ticket_type_id,
            round_index=round_index,
        ) -> str:
            connection = db.connect(db_path)
            try:
                barrier.wait(timeout=30)
                service = RegistrationService(connection)
                service.create(
                    racer,
                    session_id,
                    ticket_type_id,
                    f"stress-{round_index}-{racer.id}",
                    now=T0,
                )
                return "ok"
            except (SoldOutError, ConflictError):
                return "rejected"
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=len(racers)) as pool:
            results = list(pool.map(attempt, racers))
        assert results.count("ok") == 1, f"第 {round_index + 1} 轮成功数异常"
        row = conn.execute(
            "SELECT reserved FROM ticket_types WHERE id = ?", (ticket_type_id,)
        ).fetchone()
        assert int(row["reserved"]) == 1
        count = conn.execute(
            "SELECT COUNT(*) AS n FROM registrations WHERE session_id = ?", (session_id,)
        ).fetchone()
        assert int(count["n"]) == 1
