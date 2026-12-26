"""Weighing with a print, confirming that print and changing its slot, all at the same moment."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import DomainError
from filamentry.core.signals import Provenance
from filamentry.filament import service as filament
from filamentry.filament.schemas_slots import SlotChangeRequest
from filamentry.filament.schemas_weighing import WeighQuestion, WeighRequest
from filamentry.printer import attempts, completion, filament_use
from filamentry.printer.contracts import AttemptState
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotContent, SlotKind, UsageLine
from tests.filament_scene import enclosure_scene, follow

pytestmark = pytest.mark.postgres

type _Step = Callable[[Session], object]


@pytest.mark.parametrize("round_", range(3))
def test_three_changes_at_once_all_end_and_the_grams_come_off_once(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, round_: int
) -> None:
    follow(monkeypatch)

    with session_factory.begin() as session:
        scene = enclosure_scene(session)
        scene.load(1, "Black B", "08:06")
        hood = scene.start_print("Front hood and grille", 1, run="Plate 06")
        scene.end(hood, state=AttemptState.FAILED)
        black_b, black_c = scene.spools["Black B"], scene.spools["Black C"]
        print_id, printer_id = hood.id, scene.printer.id

    start = Barrier(3)
    steps: list[_Step] = [
        lambda session: _weigh(session, black_b, print_id),
        lambda session: _confirm(session, black_b, print_id),
        lambda session: _swap(session, printer_id, black_c),
    ]

    def run(step: _Step) -> str | None:
        """The code of a refusal. A deadlock is no refusal, and fails the test."""
        start.wait(timeout=30)

        try:
            with session_factory.begin() as session:
                step(session)
        except DomainError as refused:
            return refused.code

        return None

    with ThreadPoolExecutor(3) as pool:
        weighed, confirmed, swapped = pool.map(run, steps)

    # Whoever came second hears that the print was confirmed, or saves the weighing alone.
    assert weighed is None
    assert confirmed in (None, "already_settled")
    assert swapped is None

    filament_use.report_every_minute(session_factory)

    with session_factory() as session:
        free = spools.free_filament(session, [black_b])[black_b]
        assert (free.net_g, free.reserved_g) == (Decimal(114), Decimal(0))


def _weigh(session: Session, spool_id: UUID, print_id: UUID) -> None:
    request = WeighRequest(
        gross_g=Decimal(315),
        seen_question=WeighQuestion.MEASURED_PRINT,
        seen_attempt_id=print_id,
        use_for_print=True,
    )
    filament.save_weighing(session, OWNER, spool_id, request, str(uuid4()))


def _confirm(session: Session, spool_id: UUID, print_id: UUID) -> None:
    line = UsageLine(spool_id, 1, Decimal(40), Provenance.MANUAL)
    attempt = attempts.get_attempt(session, print_id, lock=True)
    completion.confirm(
        session, OWNER, attempt, completion.Confirmation(lines=(line,)), str(uuid4())
    )


def _swap(session: Session, printer_id: UUID, spool_id: UUID) -> None:
    """After the print, so it changes nothing about its spools."""
    request = SlotChangeRequest(
        printer_id=printer_id,
        slot_kind=SlotKind.FEEDER,
        channel=1,
        content=SlotContent.SPOOL,
        spool_id=spool_id,
    )
    filament.change_slot(session, OWNER, request)
