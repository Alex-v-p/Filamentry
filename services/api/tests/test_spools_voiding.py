"""Taking back what a print booked, and moving it to another spool. Numbers of D4 and D6."""

from dataclasses import replace
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.core.signals import Provenance
from filamentry.spools import service as spools
from filamentry.spools.administration import WeighedWhen
from filamentry.spools.contracts import AttemptTimes, ReservationState, Settlement
from filamentry.spools.print_contracts import ReturnReservation, UsageMove, VoidReason
from tests.test_activity_sentences_support import the_entry
from tests.test_spools_free_filament_support import figures
from tests.test_spools_shelf_support import (
    ENDED,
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
    planned,
    running,
    shown,
    spool,
    tell,
    weigh_scale,
)
from tests.test_spools_support import count_events, reserve, settle, states, stock_of, used

pytestmark = pytest.mark.postgres

D = Decimal


@pytest.fixture
def shelf(session: Session) -> Shelf:
    return fill_shelf(session)


def test_a_merge_takes_both_back_and_confirming_books_once(session: Session) -> None:
    """D6, routes 20 and 21: 183 g, 6 g booked, then taken back, then 4 g."""
    black_a = spool(session, "Black A", 183)
    load(session, black_a, 1, at("08:05"))
    done = over(running(from_slot(1)))
    print_id = tell(session, done)
    first = confirm(session, done, used(black_a, 6, 1))

    voided = spools.void_usage(session, print_id, "merge-key", because=VoidReason.MERGED)

    assert (voided.changed, voided.number) == (True, 2)
    [change] = voided.went_back
    assert (change.net_g_before, change.net_g_after) == figures(177, 183)
    assert shown(session, black_a) == (183, False, 0, 183, 0)

    # The same request again, and another one: nothing more goes back.
    assert not spools.void_usage(session, print_id, "merge-key", because=VoidReason.MERGED).changed
    assert not spools.void_usage(session, print_id, "other-key", because=VoidReason.MERGED).changed

    again = confirm(session, done, used(black_a, 4, 1))

    assert (first.number, again.number) == (1, 3)
    assert shown(session, black_a) == (179, False, 0, 179, 179)


def test_an_old_request_after_a_void_books_nothing(session: Session) -> None:
    """D6-plan 1.3: it answers with what counts now, and no lines."""
    black_a = spool(session, "Black A", 183)
    attempt_id = uuid4()
    settle(session, attempt_id, [used(black_a, 6)], key="first-key")
    spools.void_usage(session, attempt_id, "void-key", because=VoidReason.REMOVED)
    late = settle(session, attempt_id, [used(black_a, 6)], key="first-key")

    assert (late.changed, late.complete, late.lines) == (False, False, ())
    assert free(session, black_a).net_g == 183


def test_the_times_count_again_after_a_void(session: Session) -> None:
    """D6, route 39: the merge moves the end past a weighing, so the question comes up."""
    black_a = spool(session, "Black A", 184)
    attempt_id = uuid4()
    logged = AttemptTimes(at("18:50"), at("19:15"), at("19:15"))
    observed = AttemptTimes(at("18:50"), at("19:30"), at("19:30"))
    settle(session, attempt_id, [used(black_a, 4)], times=logged)
    weigh_scale(session, black_a, 380, at("19:20"))

    assert free(session, black_a).net_g == 180

    spools.void_usage(session, attempt_id, "void-key", because=VoidReason.MERGED)

    with pytest.raises(ConflictError) as asked:
        settle(session, attempt_id, [used(black_a, 4)], times=observed)

    assert asked.value.code == "weigh_in_during_print"

    settle(session, attempt_id, [used(black_a, 5, after_weigh_in_g=1)], times=observed)

    assert free(session, black_a).net_g == 179


def test_the_plate_waits_again_until_it_is_unlinked(session: Session, shelf: Shelf) -> None:
    """D6, routes 33 and 35."""
    done = over(running(from_slot(1, "21.54"), run_id=shelf.plate_01))
    print_id = tell(session, done)
    confirm(session, done, used(shelf.black_a, "21.54", 1))
    spools.void_usage(session, print_id, "void-key", because=VoidReason.REMOVED)

    assert states(session, shelf.plate_01) == [ReservationState.AWAITING_SETTLEMENT]
    assert free(session, shelf.black_a).reserved_g == 174

    tell(session, replace(done, planned_run_id=None, removed=True))
    note = spools.unlink_run(session, print_id, shelf.plate_01, ReturnReservation.IF_IT_FITS)

    assert note.restored
    assert states(session, shelf.plate_01) == [ReservationState.HELD]
    assert shown(session, shelf.black_a) == (192, False, 174, 18, 18)


@pytest.mark.parametrize(
    ("promised_g", "short_g", "reserved_g"), [(None, None, 174), (9, None, 183), (14, 5, 161)]
)
def test_a_removed_print_gives_its_plate_back_only_when_that_still_fits(
    session: Session, promised_g: int | None, short_g: int | None, reserved_g: int
) -> None:
    """D6, route 33: 183 g with 27 g and 147 g reserved. The 27 g was free for a while."""
    black_a = spool(session, "Black A", 183)
    plate_01 = uuid4()
    reserve(
        session,
        planned(black_a, "Plate 01", "27", "21.54", plate_01),
        planned(black_a, "Rear sleeve", "147", "133.14"),
    )
    load(session, black_a, 1, at("08:05"))
    done = over(running(from_slot(1, "21.54"), run_id=plate_01))
    print_id = tell(session, done)
    confirm(session, done, used(black_a, "21.54", 1))

    if promised_g is not None:
        reserve(session, planned(black_a, "New plate", str(promised_g), "1"))

    spools.void_usage(session, print_id, "void-key", because=VoidReason.REMOVED)
    tell(session, replace(done, planned_run_id=None, removed=True))
    revision = stock_of(session, black_a).stock_revision
    note = spools.unlink_run(session, print_id, plate_01, ReturnReservation.IF_IT_FITS)
    is_back = short_g is None

    assert note.restored is is_back
    assert note.short_g == ({} if short_g is None else {black_a: D(short_g)})
    assert free(session, black_a).reserved_g == reserved_g
    assert stock_of(session, black_a).stock_revision > revision
    assert states(session, plate_01) == [
        ReservationState.HELD if is_back else ReservationState.RELEASED
    ]


def test_a_plate_that_never_closed_comes_back_whatever_is_free(session: Session) -> None:
    """D6, route 31: its filament was never free, so nobody can have been promised it."""
    black_a = spool(session, "Black A", 183)
    plate_01 = uuid4()
    reserve(session, planned(black_a, "Plate 01", "150", "140", plate_01))
    load(session, black_a, 1, at("08:05"))
    done = over(running(from_slot(1), run_id=plate_01))
    print_id = tell(session, done)
    confirm(session, done, used(black_a, None, 1))
    spools.void_usage(session, print_id, "void-key", because=VoidReason.REMOVED)
    note = spools.unlink_run(session, print_id, plate_01, ReturnReservation.IF_IT_FITS)

    assert (note.restored, note.short_g) == (True, {})
    assert states(session, plate_01) == [ReservationState.HELD]


@pytest.mark.parametrize(
    ("after_weigh_in_g", "part_unknown", "left_g", "back_g"),
    [(5, False, 183, 188), (None, True, 188, 188)],
)
def test_only_the_part_after_a_weighing_goes_back(
    session: Session,
    shelf: Shelf,
    after_weigh_in_g: int | None,
    part_unknown: bool,
    left_g: int,
    back_g: int,
) -> None:
    label = running()
    print_id = tell(session, label)
    weigh_scale(session, shelf.black_a, 388, WEIGHED_DURING, WeighedWhen.AFTER_START, print_id)
    done = over(label)
    tell(session, done)
    line = used(shelf.black_a, 9, 1, after_weigh_in_g=after_weigh_in_g)
    confirm(session, done, replace(line, part_after_unknown=part_unknown))

    assert free(session, shelf.black_a).net_g == left_g

    spools.void_usage(session, print_id, "void-key", because=VoidReason.REMOVED)

    assert free(session, shelf.black_a).net_g == back_g


# --- What is known about the part after a weighing ------------------------------------------------


@pytest.mark.parametrize(("after_g", "left_g", "total_g"), [(0, 188, None), (6, 182, 6)])
def test_the_part_after_a_weighing_without_a_total_settles_the_line(
    session: Session, shelf: Shelf, after_g: int, left_g: int, total_g: int | None
) -> None:
    """D6, "Weighed during the print": "Yes" with unknown grams, and "No" with "At least 6 g"."""
    label = running(from_slot(1))
    print_id = tell(session, label)
    weigh_scale(session, shelf.black_a, 388, WEIGHED_DURING, WeighedWhen.AFTER_START, print_id)
    done = over(label)
    tell(session, done)
    result = confirm(session, done, used(shelf.black_a, None, 1, after_weigh_in_g=after_g))
    report = spools.attempt_usage(session, print_id)
    now = free(session, shelf.black_a)

    assert result.complete
    assert (now.net_g, now.is_upper_bound, now.new_plates_g) == figures(left_g, False, left_g - 174)
    assert (report.total_g, report.total_is_minimum) == (total_g, total_g is not None)


def test_undoing_the_weighing_opens_such_a_line_again(session: Session, shelf: Shelf) -> None:
    """D6, route 42: the hold is worked out again from the history."""
    label = running(from_slot(1))
    print_id = tell(session, label)
    weigh_scale(session, shelf.black_a, 388, WEIGHED_DURING, WeighedWhen.AFTER_START, print_id)
    done = over(label)
    tell(session, done)
    confirm(session, done, used(shelf.black_a, None, 1, after_weigh_in_g=6))
    spools.undo(session, OWNER, the_entry(session, "spool.weighed").id)

    assert shown(session, shelf.black_a) == (186, True, 174, None, 0)
    assert not spools.attempt_usage(session, print_id).complete


def test_that_part_needs_a_weighing_during_the_print(session: Session, shelf: Shelf) -> None:
    done = over(running(from_slot(1)))
    tell(session, done)

    with pytest.raises(ConflictError) as refused:
        confirm(session, done, used(shelf.black_a, None, 1, after_weigh_in_g=6))

    assert refused.value.code == "weigh_in_not_during_print"


# --- Moving to another spool ----------------------------------------------------------------------


def test_c52_unknown_grams_move_along_to_the_other_spool(session: Session) -> None:
    black_a = spool(session, "Black A", 183)
    black_c = spool(session, "Black C", 176, 203)
    load(session, black_a, 1, at("08:05"))
    done = over(running(from_slot(1), label="Test clip"))
    print_id = tell(session, done)
    confirm(session, done, used(black_a, None, 1))
    load(session, black_c, 1, at("17:59"))
    move = UsageMove(print_id, 1, black_a, black_c)
    [moved] = spools.move_usage(session, OWNER, [move], "move-key")
    [repeated] = spools.move_usage(session, OWNER, [move], "move-key")

    assert (moved.changed, repeated.changed) == (True, False)
    assert shown(session, black_a) == (183, False, 0, 183, 183)
    assert shown(session, black_c) == (176, True, 0, None, 0)
    assert count_events(session, "ledger.corrected") == 1


def test_known_grams_move_with_one_entry_that_can_be_undone(session: Session, shelf: Shelf) -> None:
    done = over(running(from_slot(1)))
    print_id = tell(session, done)
    confirm(session, done, used(shelf.black_a, 4, 1))
    spools.move_usage(
        session, OWNER, [UsageMove(print_id, 1, shelf.black_a, shelf.black_c)], "move-key"
    )

    assert free(session, shelf.black_a).net_g == 192
    assert free(session, shelf.black_c).net_g == 172

    entry = the_entry(session, "ledger.corrected")
    assert entry.summary.startswith("Moved 4 g of Two-tone label from Black A")

    undone = spools.undo(session, OWNER, entry.id)
    assert free(session, shelf.black_a).net_g == 188
    assert free(session, shelf.black_c).net_g == 176

    assert undone.event_id is not None
    spools.undo(session, OWNER, undone.event_id)
    assert free(session, shelf.black_c).net_g == 172


def test_moving_keeps_that_the_waste_is_missing(session: Session, shelf: Shelf) -> None:
    """D2, criterion 74, and S15: the grams are still the estimate without the waste."""

    def marked() -> tuple[bool, bool]:
        black_a, black_c = (stock_of(session, one) for one in (shelf.black_a, shelf.black_c))

        return black_a.prints_miss_waste, black_c.prints_miss_waste

    done = over(running(from_slot(1)))
    print_id = tell(session, done)
    estimate = used(shelf.black_a, "21.54", 1, provenance=Provenance.SLICER)
    confirm(session, done, replace(estimate, waste_missing=True, estimate_g=D("21.54")))

    assert marked() == (True, False)

    move = UsageMove(print_id, 1, shelf.black_a, shelf.black_c)
    spools.move_usage(session, OWNER, [move], "move-key")

    assert marked() == (False, True)

    undone = spools.undo(session, OWNER, the_entry(session, "ledger.corrected").id)

    assert marked() == (True, False)

    assert undone.event_id is not None
    spools.undo(session, OWNER, undone.event_id)

    assert marked() == (False, True)


def test_all_moves_or_none(session: Session, shelf: Shelf) -> None:
    first, second = uuid4(), uuid4()
    settle(session, first, [used(shelf.black_a, 4, 1)])
    settle(session, second, [used(shelf.black_a, 5, 1)])
    settle(session, second, [used(shelf.black_a, 6, 1)], corrects=1)
    moves = [
        UsageMove(attempt_id, 1, shelf.black_a, shelf.black_c) for attempt_id in (first, second)
    ]

    with pytest.raises(ConflictError) as refused:
        spools.move_usage(session, OWNER, moves, "move-key")

    assert refused.value.code == "settlement_outdated"
    assert free(session, shelf.black_c).net_g == 176


def test_several_moves_of_one_print_are_one_settlement(session: Session, shelf: Shelf) -> None:
    print_id = uuid4()
    settle(session, print_id, [used(shelf.black_a, 4, 1), used(shelf.white, 5, 2)])
    from_black = UsageMove(print_id, 1, shelf.black_a, shelf.black_c)
    from_white = UsageMove(print_id, 1, shelf.white, shelf.black_c)

    # The same move twice in one request moves its grams once.
    for _ in range(2):
        spools.move_usage(session, OWNER, [from_white, from_black, from_black], "move-key")

    usage = spools.attempt_usage(session, print_id)
    assert usage.settlement_number == 2
    assert {(line.spool_id, line.channel, line.grams) for line in usage.lines} == {
        (shelf.black_c, 1, D(4)),
        (shelf.black_c, 2, D(5)),
    }
    assert free(session, shelf.black_c).net_g == 167
    assert count_events(session, "ledger.corrected") == 1

    entry = the_entry(session, "ledger.corrected")
    assert entry.summary.startswith("Moved 9 g of a print from Black A")
    assert " and White" in entry.summary

    spools.undo(session, OWNER, entry.id)
    assert free(session, shelf.black_a).net_g == 188
    assert free(session, shelf.black_c).net_g == 176


def test_one_outdated_move_of_a_print_refuses_the_others(session: Session, shelf: Shelf) -> None:
    print_id = uuid4()
    settle(session, print_id, [used(shelf.black_a, 4, 1), used(shelf.white, 5, 2)])
    settle(session, print_id, [used(shelf.black_a, 6, 1), used(shelf.white, 5, 2)], corrects=1)
    moves = [
        UsageMove(print_id, 2, shelf.black_a, shelf.black_c),
        UsageMove(print_id, 1, shelf.white, shelf.black_c),
    ]

    with pytest.raises(ConflictError) as refused:
        spools.move_usage(session, OWNER, moves, "move-key")

    assert refused.value.code == "settlement_outdated"
    assert free(session, shelf.black_c).net_g == 176


# --- What a save would do -------------------------------------------------------------------------


def test_the_answer_before_saving_is_the_answer_after_it(session: Session, shelf: Shelf) -> None:
    done = over(running())
    tell(session, done)
    settlement = Settlement(
        attempt_id=done.attempt_id,
        planned_run_id=None,
        times=done.times,
        lines=(used(shelf.black_a, 9, 1), used(shelf.white, None, 2)),
        request_key="preview",
    )
    before = spools.free_filament(session)
    asked = spools.free_filament(session, if_settled=[settlement])

    assert spools.free_filament(session) == before
    assert count_events(session, "ledger.consumed") == 0

    confirm(session, done, *settlement.lines)

    assert spools.free_filament(session) == asked


def test_several_saves_are_answered_in_order(session: Session) -> None:
    """D6-plan 2.2, addition 7: the second print finds what the first one left."""
    white = spool(session, "White", 100, colour="White")
    settlements = [
        Settlement(uuid4(), None, AttemptTimes(at("17:00"), ENDED, ENDED), (used(white, g),), "k")
        for g in (30, 50)
    ]
    answer = spools.free_filament(session, [white], if_settled=settlements)

    assert answer[white].net_g == 20
    assert free(session, white).net_g == 100


def test_a_print_without_a_plate_holds_nothing_on_its_own_after_a_weighing(
    session: Session, shelf: Shelf
) -> None:
    done = over(running())
    tell(session, done)
    weigh_scale(session, shelf.black_a, 383, WEIGHED_AFTER)
    reserve(session, planned(shelf.black_a, "New plate", "9", "5"))

    assert free(session, shelf.black_a).new_plates_g == 0
