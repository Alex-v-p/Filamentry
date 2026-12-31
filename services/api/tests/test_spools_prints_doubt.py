"""Prints with an unknown start, and prints confirmed without knowing the spool (D4, "Slots").

A spool that was in a used slot during the print stays held until its grams are known.
"""

from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.spools import service as spools
from filamentry.spools.contracts import AttemptTimes, Settlement, SlotChange, SlotKind, UsageLine
from filamentry.spools.print_contracts import PrintReport
from tests.test_spools_shelf_support import (
    ENDED,
    PRINTER,
    at,
    confirm,
    free,
    from_slot,
    load,
    over,
    running,
    spool,
    tell,
)
from tests.test_spools_support import settle, used

pytestmark = pytest.mark.postgres


@pytest.fixture
def black_a(session: Session) -> UUID:
    spool_id = spool(session, "Black A", 192)
    load(session, spool_id, 1, at("08:05"))

    return spool_id


@pytest.fixture
def black_c(session: Session) -> UUID:
    return spool(session, "Black C", 176)


def _for_new_plates(session: Session, *spool_ids: UUID) -> list[Decimal | None]:
    return [free(session, spool_id).new_plates_g for spool_id in spool_ids]


# --- An unknown start -----------------------------------------------------------------------------


def _joined_late(seen_at: datetime) -> PrintReport:
    """The app started to follow the printer when this print was running already."""
    return replace(running(from_slot(1), started_at=None), running_seen_at=seen_at)


def _after_weighing(spool_id: UUID, used_g: int) -> UsageLine:
    """With an unknown start the print may have begun before the weighing of 08:00: it did not."""
    return used(spool_id, used_g, 1, after_weigh_in_g=used_g)


def test_a_swap_during_a_print_with_an_unknown_start_holds_both_spools(
    session: Session, black_a: UUID, black_c: UUID
) -> None:
    label = _joined_late(at("18:05"))
    print_id = tell(session, label)
    load(session, black_c, 1, at("18:10"))

    assert _for_new_plates(session, black_a, black_c) == [0, 0]

    for seen_at in (at("18:20"), at("18:21")):
        tell(session, replace(label, running_seen_at=seen_at))

        assert _for_new_plates(session, black_a, black_c) == [0, 0]

    done = replace(over(label), running_seen_at=at("18:39"))
    tell(session, done)

    assert _for_new_plates(session, black_a, black_c) == [0, 0]
    assert [one.spool_id for one in spools.spools_of_print(session, print_id)] == [black_a, black_c]

    # Only Black A has its grams, so Black C is still held.
    assert not confirm(session, done, _after_weighing(black_a, 6)).complete
    assert _for_new_plates(session, black_a, black_c) == [186, 0]

    confirm(session, done, _after_weighing(black_a, 6), _after_weighing(black_c, 3), corrects=1)

    assert _for_new_plates(session, black_a, black_c) == [186, 173]


def test_a_swap_entered_after_confirming_opens_a_line_also_with_an_unknown_start(
    session: Session, black_a: UUID, black_c: UUID
) -> None:
    label = _joined_late(at("18:05"))
    tell(session, label)
    done = replace(over(label), running_seen_at=at("18:39"))
    print_id = tell(session, done)
    confirm(session, done, _after_weighing(black_a, 6))
    changed = load(session, black_c, 1, at("18:10"))

    # It keeps Black A, so there is nothing to review.
    assert changed.prints_with_open_lines == (print_id,)
    assert changed.attempts_to_review == ()
    assert _for_new_plates(session, black_a, black_c) == [186, 0]


@pytest.mark.parametrize("swapped_at", ["18:04", "17:00"])
def test_a_swap_shortly_before_an_unknown_start_was_seen_holds_both_spools(
    session: Session, black_a: UUID, black_c: UUID, swapped_at: str
) -> None:
    """D4, "Start not known and it may lie on both sides". It was first seen at 18:05."""
    load(session, black_c, 1, at(swapped_at))
    label = _joined_late(at("18:05"))
    print_id = tell(session, label)
    assert _for_new_plates(session, black_a, black_c) == [0, 0]

    done = replace(over(label), running_seen_at=at("18:39"))
    tell(session, done)

    assert _for_new_plates(session, black_a, black_c) == [0, 0]
    [first, second] = spools.spools_of_print(session, print_id)
    assert (first.spool_id, first.in_slot_until) == (black_a, at(swapped_at))
    assert (second.spool_id, second.in_slot_from) == (black_c, at(swapped_at))


def test_a_print_with_an_unknown_start_began_after_the_one_before_it(
    session: Session, black_a: UUID, black_c: UUID
) -> None:
    """A print until 17:30 from slot 2, and Black A left slot 1 at 17:00."""
    earlier = replace(
        running(from_slot(2), started_at=at("16:00")),
        times=AttemptTimes(at("16:00"), at("17:30"), at("17:30")),
        has_ended=True,
    )
    tell(session, earlier)
    confirm(session, earlier, used(None, 0, 2))
    load(session, black_c, 1, at("17:00"))

    print_id = tell(session, _joined_late(at("18:05")))

    assert [one.spool_id for one in spools.spools_of_print(session, print_id)] == [black_c]
    assert _for_new_plates(session, black_a, black_c) == [192, 0]


@pytest.mark.parametrize("is_confirmed", [False, True])
def test_the_print_before_can_have_ended_at_any_time_since_contact_was_lost(
    session: Session, black_a: UUID, black_c: UUID, is_confirmed: bool
) -> None:
    """The earlier print was last seen at 12:00, and this one at 18:05. In between, at 15:00, Black
    C took the place of Black A."""
    earlier = replace(
        running(from_slot(2), started_at=at("11:00")),
        times=AttemptTimes(at("11:00"), at("12:00"), at("18:05")),
        running_seen_at=at("12:00"),
        has_ended=True,
    )
    tell(session, earlier)

    if is_confirmed:
        confirm(session, earlier, used(None, 0, 2))

    print_id = tell(session, _joined_late(at("18:05")))
    load(session, black_c, 1, at("15:00"))

    both = [one.spool_id for one in spools.spools_of_print(session, print_id)]
    assert both == [black_a, black_c]
    assert _for_new_plates(session, black_a, black_c) == [0, 0]


# --- Confirmed without the spool ------------------------------------------------------------------


def test_a_spool_of_another_colour_that_was_in_the_slot_stays_held(
    session: Session, black_a: UUID
) -> None:
    """The model is black, but white was in slot 4 for the whole print."""
    white = spool(session, "White", 584, colour="White")
    load(session, white, 4, at("08:05"))
    done = over(running(from_slot(4)))
    tell(session, done)
    confirm(session, done, used(None, 6, 4))

    assert _for_new_plates(session, white) == [0]

    confirm(session, done, used(white, 6, 4), corrects=1)

    assert _for_new_plates(session, white, black_a) == [578, 192]


def test_a_spool_that_moved_to_another_slot_during_the_print_stays_held(
    session: Session, black_a: UUID
) -> None:
    label = running(from_slot(1))
    tell(session, label)
    spools.assign_slot(
        session,
        OWNER,
        SlotChange(PRINTER, SlotKind.FEEDER, 2, black_a, at("18:10"), move=True),
    )
    done = over(label)
    tell(session, done)
    confirm(session, done, used(None, 6, 1))

    assert _for_new_plates(session, black_a) == [0]


# --- Asking about several prints ------------------------------------------------------------------


def test_a_preview_of_several_prints_locks_all_prints_before_any_spool(
    session: Session, black_a: UUID, black_c: UUID
) -> None:
    """Else it and a real confirmation could wait for each other in a circle."""
    reports = [over(running(from_slot(1))) for _ in range(2)]

    for report in reports:
        settle(session, report.attempt_id, [used(black_a, 1)])

    asked = [
        Settlement(
            report.attempt_id,
            None,
            AttemptTimes(at("18:01"), ENDED, ENDED),
            (used(black_c, 5),),
            "preview",
            corrects=1,
        )
        for report in reports
    ]
    locked: list[str] = []

    def note_lock(*args: object) -> None:
        statement = str(args[2])

        if "FOR UPDATE" in statement:
            locked.append("spool" if "FROM spools_spools" in statement else "print")

    connection = session.connection()
    event.listen(connection, "before_cursor_execute", note_lock)

    try:
        spools.free_filament(session, [black_c], if_settled=asked)
    finally:
        event.remove(connection, "before_cursor_execute", note_lock)

    assert locked[:3] == ["print", "print", "spool"]
