"""Prints are locked before spools, also when one transaction reports several of them."""

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.filament import service as filament
from filamentry.filament.schemas_weighing import WeighRequest
from filamentry.printer import attempts, filament_use
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState
from tests.filament_scene import Scene, at, enclosure_scene, follow

pytestmark = pytest.mark.postgres

type _Prepare = Callable[[Scene], tuple[UUID, _Step]]
type _Step = Callable[[Session], object]


def _log_the_same_print(scene: Scene) -> tuple[UUID, _Step]:
    observed = scene.start_print("Test clip", 1)
    logged = NewAttempt(AttemptState.SUCCEEDED, name="Clip", ended_at=at("18:30"))

    return observed.id, lambda session: attempts.log(session, OWNER, logged)


def _report_what_is_open(scene: Scene) -> tuple[UUID, _Step]:
    """The first print has news, so its report locks spools."""
    first = scene.end(scene.start_print("Hook", 1))
    second = scene.start_print("Clip", 2, started="18:41", seen="18:45")
    assert first.id < second.id
    first.label = "Desk hook"

    return second.id, filament_use.report_open_prints


def _weigh_with_a_confirmed_print(scene: Scene) -> tuple[UUID, _Step]:
    scene.load(1, "Black B", "08:06")
    hood = scene.end(scene.start_print("Hood", 1, run="Plate 06"), state=AttemptState.FAILED)
    scene.confirm(hood, {"Black B": "40"})
    spool_id = scene.spools["Black B"]
    request = WeighRequest(gross_g=Decimal(315), seen_attempt_id=hood.id, use_for_print=True)

    return hood.id, lambda session: filament.save_weighing(
        session, OWNER, spool_id, request, str(uuid4())
    )


@pytest.mark.parametrize(
    "prepare", [_log_the_same_print, _report_what_is_open, _weigh_with_a_confirmed_print]
)
def test_whoever_waits_for_a_print_holds_no_spool_yet(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, prepare: _Prepare
) -> None:
    """The tracker closes the print meanwhile: it holds the print and then locks the spools."""
    follow(monkeypatch)

    with session_factory.begin() as session:
        print_id, step = prepare(enclosure_scene(session))

    def run() -> None:
        with session_factory.begin() as session:
            step(session)

    with ThreadPoolExecutor(1) as pool:
        with session_factory.begin() as tracker:
            filament_use.hold_prints(tracker, [print_id])
            waiting = pool.submit(run)
            _wait_until_blocked(tracker)

            # A spool that the other one holds would be refused here at once.
            tracker.execute(text("SELECT id FROM spools_spools FOR UPDATE NOWAIT"))

        waiting.result(timeout=30)


def _wait_until_blocked(session: Session) -> None:
    """Until another connection waits for a lock of this one."""
    is_blocked = text(
        "SELECT count(*) FROM pg_locks"
        " WHERE NOT granted AND pg_backend_pid() = ANY (pg_blocking_pids(pid))"
    )
    give_up_at = time.monotonic() + 15

    while not session.scalar(is_blocked):
        assert time.monotonic() < give_up_at, "nobody waited for the print"
        time.sleep(0.02)
