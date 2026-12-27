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
from filamentry.filament.schemas_slots import SlotChangeRequest
from filamentry.filament.schemas_weighing import WeighRequest
from filamentry.printer import attempts, filament_use
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState
from filamentry.spools.contracts import SlotContent, SlotKind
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


def _change_a_slot(scene: Scene) -> tuple[UUID, UUID]:
    """Black C is in slot 1 since before a print that is confirmed on it. Returns both."""
    request = _black_c_since(scene, "17:00")
    changed = filament.change_slot(scene.session, OWNER, request)
    clip = scene.end(scene.start_print("Clip", 1))
    scene.confirm(clip, {"Black C": "9"})
    assert changed.event_id is not None

    return clip.id, changed.event_id


def _black_c_since(scene: Scene, since: str) -> SlotChangeRequest:
    return SlotChangeRequest(
        printer_id=scene.printer.id,
        slot_kind=SlotKind.FEEDER,
        channel=1,
        content=SlotContent.SPOOL,
        spool_id=scene.spools["Black C"],
        since=at(since),
    )


def _undo_a_slot_change(scene: Scene) -> tuple[UUID, _Step]:
    print_id, event_id = _change_a_slot(scene)

    return print_id, lambda session: filament.undo(session, OWNER, [event_id])


def _correct_since_when(scene: Scene) -> tuple[UUID, _Step]:
    print_id, _ = _change_a_slot(scene)
    during_the_print = _black_c_since(scene, "18:20")

    return print_id, lambda session: filament.change_slot(session, OWNER, during_the_print)


@pytest.mark.parametrize(
    "prepare",
    [
        _log_the_same_print,
        _report_what_is_open,
        _weigh_with_a_confirmed_print,
        _undo_a_slot_change,
        _correct_since_when,
    ],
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

            # A spool, or a print of the ledger, that the other one holds is refused here at once.
            tracker.execute(text("SELECT id FROM spools_spools FOR UPDATE NOWAIT"))
            tracker.execute(text("SELECT attempt_id FROM spools_attempts FOR UPDATE NOWAIT"))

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
