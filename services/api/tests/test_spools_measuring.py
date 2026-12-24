"""What a weighing says about a print (D4, rows 3 and 4; D6, "A weighing measured this print")."""

from dataclasses import replace
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.signals import Provenance
from filamentry.spools import service as spools
from filamentry.spools.administration import (
    NewReading,
    NewSpool,
    SpoolDescription,
    UsageSuggestion,
    WeighedWhen,
)
from filamentry.spools.contracts import SlotKind
from filamentry.spools.print_contracts import (
    Measured,
    NotMeasured,
    NotMeasuredReason,
    PrintReport,
)
from tests.test_spools_free_filament_support import figures
from tests.test_spools_shelf_support import (
    WEIGHED_AFTER,
    WEIGHED_DURING,
    Shelf,
    at,
    confirm,
    fill_shelf,
    free,
    from_slot,
    load,
    over,
    running,
    spool,
    tell,
    weigh_scale,
)
from tests.test_spools_support import count_events, used

pytestmark = pytest.mark.postgres


@pytest.fixture
def shelf(session: Session) -> Shelf:
    return fill_shelf(session)


@pytest.fixture
def failed(session: Session, shelf: Shelf) -> PrintReport:
    """Plate 06 failed on Black B, 158 g before it."""
    load(session, shelf.black_b, 3, at("08:05"))
    done = over(
        running(from_slot(3, "135.23"), label="Plate 06", run_id=shelf.plate_06), result="failed"
    )
    tell(session, done)

    return done


def _suggested(session: Session, spool_id: UUID, gross_g: int = 315) -> UsageSuggestion | None:
    reading = NewReading(gross_g=Decimal(gross_g), measured_at=WEIGHED_AFTER)

    trial = session.begin_nested()
    suggestion = spools.record_reading(session, OWNER, spool_id, reading).suggestion
    trial.rollback()

    return suggestion


def test_c6_the_difference_is_the_print_and_only_a_proposal(
    session: Session, shelf: Shelf, failed: PrintReport
) -> None:
    suggestion = _suggested(session, shelf.black_b)

    assert suggestion is not None
    assert suggestion.used_g == 44
    [proposed] = suggestion.prints
    assert (proposed.attempt_id, proposed.planned_run_id) == (failed.attempt_id, shelf.plate_06)

    weigh_scale(session, shelf.black_b, 315, WEIGHED_AFTER)
    measured = spools.measured_by_weighing(session, failed.attempt_id)

    assert measured == {shelf.black_b: Measured(Decimal(44))}
    assert count_events(session, "ledger.consumed") == 0

    # C7: confirmed later with those grams, the amount stays.
    confirm(session, failed, used(shelf.black_b, 44, 1, provenance=Provenance.MEASURED))

    assert free(session, shelf.black_b).net_g == 114


@pytest.mark.parametrize("change", [{"result": None}, {"same_print_open": True}])
def test_nothing_is_proposed_for_a_print_that_cannot_be_confirmed_from_here(
    session: Session, shelf: Shelf, failed: PrintReport, change: dict[str, Any]
) -> None:
    """D4: an unknown result, or an open question "is it the same print?"."""
    tell(session, replace(failed, **change))

    assert _suggested(session, shelf.black_b) is None


def test_two_prints_measure_neither(session: Session, shelf: Shelf, failed: PrintReport) -> None:
    second = over(running(from_slot(3), started_at=at("18:45")), at("18:55"))
    tell(session, second)

    assert _suggested(session, shelf.black_b) is None

    weigh_scale(session, shelf.black_b, 315, WEIGHED_AFTER)
    other = NotMeasured(NotMeasuredReason.OTHER_PRINT)

    for one in (failed, second):
        assert spools.measured_by_weighing(session, one.attempt_id) == {shelf.black_b: other}


@pytest.mark.parametrize(
    ("before", "gross_g", "reason"),
    [
        ("nothing", None, NotMeasuredReason.NOT_WEIGHED),
        ("rough", 315, NotMeasuredReason.ROUGH),
        ("estimated", 315, NotMeasuredReason.ESTIMATED),
        ("during", 280, NotMeasuredReason.AT_MOST),
        ("heavier", 365, NotMeasuredReason.NOT_LIGHTER),
    ],
)
def test_why_a_weighing_does_not_measure_the_print(
    session: Session,
    shelf: Shelf,
    failed: PrintReport,
    before: str,
    gross_g: int | None,
    reason: NotMeasuredReason,
) -> None:
    if before == "rough":
        rough = NewReading(rough_net_g=Decimal(150), measured_at=at("17:00"))
        spools.record_reading(session, OWNER, shelf.black_b, rough)
    if before == "during":
        weigh_scale(
            session,
            shelf.black_b,
            291,
            WEIGHED_DURING,
            WeighedWhen.AFTER_START,
            failed.attempt_id,
        )
    if before == "estimated":
        earlier = over(running(from_slot(3), started_at=at("16:00")), at("17:00"))
        tell(session, earlier)
        confirm(
            session,
            earlier,
            used(shelf.black_b, 10, 1, provenance=Provenance.SLICER),
            ended=at("17:00"),
        )
    if gross_g is not None:
        assert _suggested(session, shelf.black_b, gross_g) is None
        weigh_scale(session, shelf.black_b, gross_g, WEIGHED_AFTER)

    assert spools.measured_by_weighing(session, failed.attempt_id) == {
        shelf.black_b: NotMeasured(reason)
    }


def test_c23_a_rough_amount_before_gives_no_use(session: Session) -> None:
    black_e = spools.add_spool(session, OWNER, _rough_500())
    load(session, black_e, 1, at("08:05"))
    done = over(running(from_slot(1), label="Desk hook"))
    tell(session, done)
    result = spools.record_reading(
        session,
        OWNER,
        black_e,
        NewReading(Decimal(500), tare_g=Decimal(200), measured_at=WEIGHED_AFTER),
    )

    assert (result.net_g, result.suggestion) == figures(300, None)


def _rough_500() -> NewSpool:
    return NewSpool(
        SpoolDescription("Black E", "PETG", colour_name="Black"),
        NewReading(rough_net_g=Decimal(500), measured_at=at("08:00")),
    )


def test_c48_what_it_had_used_by_the_weighing(session: Session, shelf: Shelf) -> None:
    label = running()
    print_id = tell(session, label)
    weigh_scale(session, shelf.black_a, 388, WEIGHED_DURING, WeighedWhen.AFTER_START, print_id)
    tell(session, over(label))

    assert spools.used_before_weighing(session, print_id, shelf.black_a) == 4
    assert spools.used_before_weighing(session, print_id, shelf.white) is None

    other = running(from_slot(1), started_at=at("17:00"))
    tell(session, over(other, at("17:30")))

    assert spools.used_before_weighing(session, print_id, shelf.black_a) is None


def test_the_lines_of_the_form_name_every_spool_of_a_swap(session: Session, shelf: Shelf) -> None:
    label = running(from_slot(1, "21.54"), from_slot(2, "5", colour="White"))
    print_id = tell(session, label)
    load(session, shelf.black_c, 1, at("18:10"))
    tell(session, over(label))
    first, second, white = spools.spools_of_print(session, print_id)

    assert (first.spool_id, first.in_slot_from, first.in_slot_until) == (
        shelf.black_a,
        None,
        at("18:10"),
    )
    assert (second.spool_id, second.in_slot_from, second.estimate_g) == (
        shelf.black_c,
        at("18:10"),
        None,
    )
    assert (white.spool_id, white.slot_kind, white.channel, white.estimate_g) == (
        shelf.white,
        SlotKind.FEEDER,
        2,
        Decimal(5),
    )


def test_an_unknown_slot_gives_a_line_without_a_spool(session: Session) -> None:
    spool(session, "Black A", 192)
    print_id = tell(session, running(from_slot(4)))
    [line] = spools.spools_of_print(session, print_id)

    assert (line.spool_id, line.channel) == (None, 4)
