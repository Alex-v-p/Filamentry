"""What prints hold on the spools, from the reports of the printer and what is in the slots.

The numbers are those of D4 and D6. "C29" is acceptance criterion 29 of D4.
"""

from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.spools import service as spools
from filamentry.spools.administration import EntryKind, NewAdjustment, WeighedWhen
from filamentry.spools.contracts import SlotChange, SlotKind
from filamentry.spools.free_filament_types import FreeUnknownUntil, HeldAs, HoldPhase
from filamentry.spools.print_contracts import PrintUse
from tests.test_spools_free_filament_support import figures
from tests.test_spools_shelf_support import (
    PRINTER,
    STARTED,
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
from tests.test_spools_support import reserve, stock_of, used

pytestmark = pytest.mark.postgres

D = Decimal


@pytest.fixture
def shelf(session: Session) -> Shelf:
    return fill_shelf(session)


# --- A print outside the plan ---------------------------------------------------------------------


def test_c1_the_plan_reserves_and_leaves_the_rest_free(session: Session, shelf: Shelf) -> None:
    assert shown(session, shelf.black_a) == (192, False, 174, 18, 18)
    assert shown(session, shelf.black_b) == (158, False, 150, 8, 8)
    assert shown(session, shelf.black_c) == (176, False, 162, 14, 14)
    assert shown(session, shelf.white) == (584, False, 565, 19, 19)


def test_i114_a_print_without_an_estimate_holds_its_spools_whole(
    session: Session, shelf: Shelf
) -> None:
    label = running()

    assert spools.report_print(session, label)
    assert not spools.report_print(session, label)
    assert shown(session, shelf.black_a) == (192, False, 174, 18, 0)
    assert shown(session, shelf.white) == (584, False, 565, 19, 0)
    assert shown(session, shelf.black_c)[-1] == 14

    with pytest.raises(ConflictError) as refused:
        reserve(session, planned(shelf.black_a, "New plate", "5", "1"))

    assert refused.value.code == "not_enough_filament"

    tell(session, over(label))

    assert shown(session, shelf.black_a)[-1] == 0

    confirm(session, over(label), used(shelf.black_a, 9, 1), used(shelf.white, 6, 2))

    assert shown(session, shelf.black_a) == (183, False, 174, 9, 9)
    assert shown(session, shelf.white) == (578, False, 565, 13, 13)


def test_a_report_makes_an_open_preview_outdated_only_when_a_hold_changes(
    session: Session, shelf: Shelf
) -> None:
    label = running()
    before = stock_of(session, shelf.black_a).stock_revision
    tell(session, label)
    held = stock_of(session, shelf.black_a).stock_revision
    tell(session, replace(label, running_seen_at=at("18:05")))

    assert held > before
    assert stock_of(session, shelf.black_a).stock_revision == held


def test_c31_a_current_estimate_holds_only_that(session: Session, shelf: Shelf) -> None:
    tell(session, running(from_slot(1, "21.54")))

    now = free(session, shelf.black_a)
    assert (now.reserved_g, now.short_g, now.new_plates_g) == figures(201, 9, 0)
    assert HeldAs.LINKED_ESTIMATE in {hold.held_as for hold in now.holds}


def test_c31_an_estimate_leaves_the_rest_of_an_unplanned_spool_free(session: Session) -> None:
    black_e = spool(session, "Black E", 500)
    load(session, black_e, 1, at("08:05"))
    tell(session, running(from_slot(1, "21.54")))

    assert shown(session, black_e) == (500, False, 27, 473, 473)


@pytest.mark.parametrize(
    "use",
    [
        from_slot(1, "21.54", colour="White"),
        replace(from_slot(1, "21.54"), material="PLA"),
        replace(from_slot(1, "21.54"), material=None),
    ],
)
def test_an_estimate_for_another_filament_says_nothing_about_the_spool(
    session: Session, use: PrintUse
) -> None:
    black_e = spool(session, "Black E", 500)
    load(session, black_e, 1, at("08:05"))
    tell(session, running(use))

    assert shown(session, black_e) == (500, False, 0, 500, 0)


def test_a_removed_print_holds_nothing_and_put_back_it_holds_again(
    session: Session, shelf: Shelf
) -> None:
    label = running()
    tell(session, label)
    tell(session, replace(label, removed=True))

    assert shown(session, shelf.black_a)[-1] == 18

    tell(session, label)

    assert shown(session, shelf.black_a)[-1] == 0


# --- Weighed during and after it ------------------------------------------------------------------


def test_c29_a_weighing_during_the_print_frees_nothing_and_one_after_it_does(
    session: Session, shelf: Shelf
) -> None:
    label = running()
    print_id = tell(session, label)
    weigh_scale(session, shelf.black_a, 388, WEIGHED_DURING, WeighedWhen.AFTER_START, print_id)

    assert shown(session, shelf.black_a) == (188, True, 174, 14, 0)

    tell(session, over(label))
    weigh_scale(session, shelf.black_a, 383, WEIGHED_AFTER)

    assert shown(session, shelf.black_a) == (183, False, 174, 9, 9)
    assert shown(session, shelf.white)[-1] == 0


def test_c8_c43_what_is_known_when_confirming_decides(session: Session, shelf: Shelf) -> None:
    label = running()
    print_id = tell(session, label)
    weigh_scale(session, shelf.black_a, 388, WEIGHED_DURING, WeighedWhen.AFTER_START, print_id)
    done = over(label)
    tell(session, done)
    white = used(shelf.white, 6, 2)

    with pytest.raises(ConflictError) as asked:
        confirm(session, done, used(shelf.black_a, 9, 1), white)

    assert asked.value.code == "weigh_in_during_print"

    # "I don't know": only the total.
    total = replace(used(shelf.black_a, 9, 1), part_after_unknown=True)
    result = confirm(session, done, total, white)
    now = free(session, shelf.black_a)

    assert result.complete
    assert (now.net_g, now.is_upper_bound, now.reserved_g) == figures(188, True, 174)
    assert (now.free_g, now.free_unknown_until) == (None, FreeUnknownUntil.WEIGHED)
    assert (now.new_plates_g, now.short_g) == figures(5, 0)

    with pytest.raises(ConflictError):
        reserve(session, planned(shelf.black_a, "Two grams", "6", "2"))

    # The part after the weighing, entered later (D6, route 27).
    known = used(shelf.black_a, 9, 1, after_weigh_in_g=5)
    confirm(session, done, known, white, corrects=1)

    assert shown(session, shelf.black_a) == (183, False, 174, 9, 9)

    unknown = confirm(session, done, used(shelf.black_a, None, 1), white, corrects=2)

    assert not unknown.complete
    assert shown(session, shelf.black_a) == (188, True, 174, None, 0)


def test_i_am_not_sure_keeps_the_weighing_without_counting_it(
    session: Session, shelf: Shelf
) -> None:
    label = running()
    print_id = tell(session, label)
    result = weigh_scale(
        session, shelf.black_a, 388, WEIGHED_DURING, WeighedWhen.NOT_SURE, print_id
    )

    assert (result.is_latest, result.not_counted) == (False, "order_unknown")
    assert shown(session, shelf.black_a) == (192, True, 174, 18, 0)

    done = over(label)
    tell(session, done)
    confirm(session, done, used(shelf.black_a, 9, 1), used(shelf.white, 6, 2))

    assert shown(session, shelf.black_a) == (183, False, 174, 9, 9)


@pytest.mark.parametrize("started_at", [STARTED, None])
def test_before_the_print_started_takes_the_whole_print_off(
    session: Session, shelf: Shelf, started_at: datetime | None
) -> None:
    label = replace(running(), times=replace(running().times, started_at=started_at))
    print_id = tell(session, label)
    weigh_scale(session, shelf.black_a, 388, WEIGHED_DURING, WeighedWhen.BEFORE, print_id)

    assert shown(session, shelf.black_a) == (188, False, 174, 14, 0)

    done = over(label)
    tell(session, done)
    confirm(session, done, used(shelf.black_a, 9, 1), used(shelf.white, None, 2))

    assert shown(session, shelf.black_a)[:2] == (179, False)


def test_the_place_in_the_history_counts_and_not_the_time_of_saving(
    session: Session, shelf: Shelf
) -> None:
    print_id = tell(session, running())
    weigh_scale(session, shelf.black_a, 388, WEIGHED_DURING, WeighedWhen.AFTER_START, print_id)
    late = weigh_scale(session, shelf.black_a, 390, at("18:15"), WeighedWhen.BEFORE, print_id)

    assert not late.is_latest
    assert free(session, shelf.black_a).net_g == 188


def test_c39_after_it_ended_stands_until_the_printer_says_otherwise(
    session: Session, shelf: Shelf
) -> None:
    lost = replace(running(), running_seen_at=at("18:21"))
    print_id = tell(session, lost)
    weigh_scale(session, shelf.black_a, 388, at("18:30"), WeighedWhen.AFTER_END, print_id)

    assert shown(session, shelf.black_a) == (188, False, 174, 14, 14)
    assert shown(session, shelf.white)[-1] == 0

    # An end that nobody saw, with a range around the weighing, leaves the answer as it is.
    gap = replace(
        over(lost), times=replace(lost.times, ended_after=at("18:21"), ended_by=at("18:52"))
    )
    tell(session, gap)

    assert shown(session, shelf.black_a) == (188, False, 174, 14, 14)

    tell(session, replace(over(lost, at("18:52")), running_seen_at=at("18:52")))

    assert shown(session, shelf.black_a) == (188, True, 174, 14, 0)


# --- A print of the plan --------------------------------------------------------------------------


def test_c36_c42_a_plate_of_the_plan_weighed_halfway(session: Session, shelf: Shelf) -> None:
    load(session, shelf.black_b, 3, at("08:05"))
    plate = running(from_slot(3, "135.23"), label="Plate 06", run_id=shelf.plate_06)
    print_id = tell(session, plate)

    assert shown(session, shelf.black_b) == (158, False, 150, 8, 8)

    weigh_scale(session, shelf.black_b, 291, WEIGHED_DURING, WeighedWhen.AFTER_START, print_id)
    now = free(session, shelf.black_b)

    assert (now.net_g, now.is_upper_bound, now.reserved_g, now.short_g) == figures(90, True, 150, 0)
    assert (now.free_g, now.free_unknown_until) == (None, FreeUnknownUntil.PRINT_ENDS)

    done = over(plate)
    tell(session, done)

    assert free(session, shelf.black_b).free_unknown_until is FreeUnknownUntil.PRINT_CONFIRMED

    total = replace(used(shelf.black_b, "135.23", 1), part_after_unknown=True)
    confirm(session, done, total)
    now = free(session, shelf.black_b)

    assert (now.net_g, now.is_upper_bound, now.reserved_g) == figures(90, True, 0)
    assert (now.free_unknown_until, now.new_plates_g) == figures(FreeUnknownUntil.WEIGHED, 0)

    confirm(session, done, used(shelf.black_b, "135.23", 1, after_weigh_in_g="67.23"), corrects=1)

    assert shown(session, shelf.black_b) == (D("22.77"), False, 0, D("22.77"), D("22.77"))

    weigh_scale(session, shelf.black_b, 224, WEIGHED_AFTER)

    assert shown(session, shelf.black_b) == (23, False, 0, 23, 23)


@pytest.mark.parametrize(
    ("gross_g", "left_g", "new_g", "short_g"), [(376, 176, 2, 0), (340, 140, 0, 7)]
)
def test_c37_short_compares_with_the_other_reservations(
    session: Session, shelf: Shelf, gross_g: int, left_g: int, new_g: int, short_g: int
) -> None:
    print_id = tell(session, running(from_slot(1, "21.54"), run_id=shelf.plate_01))
    weigh_scale(session, shelf.black_a, gross_g, WEIGHED_DURING, WeighedWhen.AFTER_START, print_id)
    now = free(session, shelf.black_a)

    assert (now.net_g, now.reserved_g, now.new_plates_g) == figures(left_g, 174, new_g)
    assert (now.short_g, now.short_is_at_least) == figures(short_g, short_g > 0)


def test_a11_a_total_without_the_part_after_the_weighing(session: Session) -> None:
    """acceptance A11, as ruled: at most 138 g, free is unknown and new plates get 2 g."""
    black_b = spool(session, "Black B", 158, 201)
    run_id = uuid4()
    reserve(session, planned(black_b, "Plate 06", "150", "135.23", run_id))
    load(session, black_b, 3, at("08:05"))
    plate = running(from_slot(3, "135.23"), run_id=run_id)
    print_id = tell(session, plate)
    weigh_scale(session, black_b, 339, WEIGHED_DURING, WeighedWhen.AFTER_START, print_id)
    done = over(plate)
    tell(session, done)

    with pytest.raises(ConflictError) as asked:
        confirm(session, done, used(black_b, "135.23", 1))

    assert asked.value.code == "weigh_in_during_print"
    assert free(session, black_b).net_g == 138

    confirm(session, done, replace(used(black_b, "135.23", 1), part_after_unknown=True))

    assert shown(session, black_b) == (138, True, 0, None, D("2.77"))


def test_c51_a_plate_printed_from_another_spool(session: Session, shelf: Shelf) -> None:
    load(session, shelf.black_c, 3, at("08:05"))
    plate = running(from_slot(3, "21.54"), label="Plate 01", run_id=shelf.plate_01)
    tell(session, plate)
    planned_on, printed_from = free(session, shelf.black_a), free(session, shelf.black_c)

    assert (printed_from.reserved_g, printed_from.short_g) == figures(189, 13)
    assert planned_on.reserved_g == 174
    [away] = [hold for hold in planned_on.holds if hold.planned_run_id == shelf.plate_01]
    assert (away.phase, away.print_id) == (HoldPhase.ON_ANOTHER_SPOOL, plate.attempt_id)

    done = over(plate)
    tell(session, done)
    confirm(session, done, used(shelf.black_c, "21.54", 3))

    # Route 9: with the save, what was reserved on the planned spool is released too.
    assert shown(session, shelf.black_a) == (192, False, 147, 45, 45)
    assert free(session, shelf.black_c).net_g == D("154.46")


def test_c51_without_a_current_estimate_the_whole_other_spool_is_held(
    session: Session, shelf: Shelf
) -> None:
    black_e = spool(session, "Black E", 1000)
    load(session, black_e, 3, at("08:05"))
    tell(session, running(from_slot(3), run_id=shelf.plate_01))

    assert shown(session, black_e) == (1000, False, 0, 1000, 0)


# --- After the print ------------------------------------------------------------------------------


def test_c45_confirmed_without_grams_after_a_weighing_is_settled(
    session: Session, shelf: Shelf
) -> None:
    load(session, shelf.black_b, 3, at("08:05"))
    plate = running(from_slot(3, "135.23"), run_id=shelf.plate_06)
    done = over(plate, result="failed")
    tell(session, done)
    weigh_scale(session, shelf.black_b, 315, WEIGHED_AFTER)
    waiting = free(session, shelf.black_b)

    # C27: free is 114 g, and the reservation stays listed until the print is confirmed.
    assert (waiting.free_g, waiting.reserved_g, waiting.listed_g) == figures(114, 0, 150)

    result = confirm(session, done, used(shelf.black_b, None, 1))

    assert result.complete
    assert shown(session, shelf.black_b) == (114, False, 0, 114, 114)
    assert free(session, shelf.black_b).listed_g == 0


def test_c44_one_spool_known_and_the_other_not(session: Session, shelf: Shelf) -> None:
    done = over(running())
    tell(session, done)
    result = confirm(session, done, used(shelf.black_a, 9, 1), used(shelf.white, None, 2))

    assert not result.complete
    assert shown(session, shelf.black_a) == (183, False, 174, 9, 9)
    assert shown(session, shelf.white) == (584, True, 565, None, 0)

    confirm(session, done, used(shelf.black_a, 9, 1), used(shelf.white, 6, 2), corrects=1)

    assert shown(session, shelf.white) == (578, False, 565, 13, 13)


def test_route_26_a_correction_to_unknown_brings_no_reservation_back(session: Session) -> None:
    black_a = spool(session, "Black A", 183)
    plate_01, rear_sleeve = uuid4(), uuid4()
    reserve(
        session,
        planned(black_a, "Plate 01", "27", "21.54", plate_01),
        planned(black_a, "Rear sleeve", "147", "133.14", rear_sleeve),
    )
    load(session, black_a, 1, at("08:05"))
    done = over(running(from_slot(1, "21.54"), run_id=plate_01))
    tell(session, done)
    confirm(session, done, used(black_a, "21.54", 1))
    confirm(session, done, used(black_a, None, 1), corrects=1)

    assert shown(session, black_a) == (183, True, 147, None, 0)


def test_route_26_neither_does_the_estimate_of_a_print_outside_the_plan(session: Session) -> None:
    black_e = spool(session, "Black E", 500)
    load(session, black_e, 1, at("08:05"))
    done = over(running(from_slot(1, "21.54")))
    tell(session, done)
    confirm(session, done, used(black_e, None, 1))

    assert free(session, black_e).reserved_g == 27

    confirm(session, done, used(black_e, 20, 1), corrects=1)
    confirm(session, done, used(black_e, None, 1), corrects=2)

    assert free(session, black_e).reserved_g == 0


# --- Unknown spools -------------------------------------------------------------------------------


def test_c33_an_unknown_slot_holds_every_spool_that_is_not_in_another_one(
    session: Session, shelf: Shelf
) -> None:
    label = running()
    tell(session, label)
    spools.clear_slot(session, OWNER, SlotChange(PRINTER, SlotKind.FEEDER, 1, None, at("18:16")))
    everything = (shelf.black_a, shelf.black_b, shelf.black_c, shelf.white)

    assert [shown(session, one)[-1] for one in everything] == [0, 0, 0, 0]

    done = over(label)
    tell(session, done)
    white = used(shelf.white, 6, 2)
    unknown = confirm(session, done, used(shelf.black_a, 6, 1), used(None, 3, 1), white)

    assert not unknown.complete
    assert [shown(session, one)[-1] for one in everything] == [12, 0, 0, 13]

    # Weighed after the print, a spool can't have lost anything since.
    weigh_scale(session, shelf.black_c, 379, WEIGHED_AFTER)

    assert [shown(session, one)[-1] for one in everything] == [12, 0, 14, 13]

    # 0 g on an unknown spool: there was no other spool.
    settled = confirm(session, done, used(shelf.black_a, 9, 1), used(None, 0, 1), white, corrects=1)

    assert settled.complete
    assert [shown(session, one)[-1] for one in everything] == [9, 8, 14, 13]


def test_a_model_leaves_out_the_spools_that_do_not_fit(session: Session, shelf: Shelf) -> None:
    orange = spool(session, "Orange 1", 612, colour="Orange", material="PLA")
    tell(session, running(from_slot(4)))

    assert shown(session, orange)[-1] == 612
    assert shown(session, shelf.black_b)[-1] == shown(session, shelf.black_c)[-1] == 0
    # In another known slot.
    assert shown(session, shelf.black_a)[-1] == 18


def test_when_the_slot_is_unknown_no_slot_counts_as_another_one(
    session: Session, shelf: Shelf
) -> None:
    tell(session, running(PrintUse(material="PETG", colour_name="Black")))

    assert shown(session, shelf.black_a)[-1] == 0
    assert shown(session, shelf.white)[-1] == 19


def test_choosing_the_spool_frees_the_others(session: Session, shelf: Shelf) -> None:
    done = over(running(from_slot(4)))
    tell(session, done)
    tell(session, replace(done, uses=(replace(from_slot(4), chosen_spool_id=shelf.black_c),)))

    assert shown(session, shelf.black_b)[-1] == 8
    assert shown(session, shelf.black_c)[-1] == 0


# --- A spool changed during the print -------------------------------------------------------------


@pytest.mark.parametrize("estimate_g", [None, "21.54"])
def test_c49_both_spools_are_held_from_the_swap(
    session: Session, shelf: Shelf, estimate_g: str | None
) -> None:
    label = running(from_slot(1, estimate_g))
    tell(session, label)
    load(session, shelf.black_c, 1, at("18:10"))

    assert shown(session, shelf.black_a)[-2:] == (18, 0)
    assert shown(session, shelf.black_c)[-2:] == (14, 0)

    done = over(label)
    tell(session, done)
    confirm(session, done, used(shelf.black_a, 6, 1), used(shelf.black_c, 3, 1))

    assert shown(session, shelf.black_a)[-2:] == (12, 12)
    assert shown(session, shelf.black_c) == (173, False, 162, 11, 11)

    confirm(session, done, used(shelf.black_a, 6, 1), used(shelf.black_c, None, 1), corrects=1)

    assert shown(session, shelf.black_c) == (176, True, 162, None, 0)

    weigh_scale(session, shelf.black_c, 376, WEIGHED_AFTER)

    assert shown(session, shelf.black_c) == (173, False, 162, 11, 11)


def test_c50_a_change_in_a_slot_the_print_does_not_use_holds_nothing(
    session: Session, shelf: Shelf
) -> None:
    tell(session, running())
    load(session, shelf.black_c, 3, at("18:10"))

    assert shown(session, shelf.black_c)[-2:] == (14, 14)


def test_a_weighing_from_before_the_spool_went_in_counts_as_before_the_print(
    session: Session, shelf: Shelf
) -> None:
    label = running(from_slot(1))
    tell(session, label)
    weigh_scale(session, shelf.black_c, 378, at("18:05"))
    load(session, shelf.black_c, 1, at("18:10"))
    done = over(label)
    tell(session, done)
    confirm(session, done, used(shelf.black_a, 6, 1), used(shelf.black_c, 3, 1))

    assert free(session, shelf.black_c).net_g == 172


def test_route_44_a_swap_entered_after_confirming_opens_a_line(
    session: Session, shelf: Shelf
) -> None:
    done = over(running(from_slot(1, "21.54")))
    print_id = tell(session, done)

    assert confirm(session, done, used(shelf.black_a, "21.54", 1)).complete

    changed = load(session, shelf.black_c, 1, at("18:10"))

    assert changed.prints_with_open_lines == (print_id,)
    assert changed.attempts_to_review == ()
    assert not spools.attempt_usage(session, print_id).complete
    assert free(session, shelf.black_a).net_g == D("170.46")
    assert shown(session, shelf.black_c) == (176, True, 162, None, 0)

    confirm(session, done, used(shelf.black_a, "21.54", 1), used(shelf.black_c, 0, 1), corrects=1)

    assert spools.attempt_usage(session, print_id).complete
    assert shown(session, shelf.black_c) == (176, False, 162, 14, 14)


def test_c12_a_swap_from_before_the_start_moves_the_running_print(
    session: Session, shelf: Shelf
) -> None:
    tell(session, running(from_slot(1)))
    load(session, shelf.black_c, 1, at("18:00"))

    assert shown(session, shelf.black_a)[-1] == 18
    assert shown(session, shelf.black_c)[-1] == 0


def test_an_emptied_slot_adds_no_spool_until_the_next_one_goes_in(
    session: Session, shelf: Shelf
) -> None:
    tell(session, running(from_slot(1)))
    load(session, None, 1, at("18:10"))

    assert shown(session, shelf.black_b)[-1] == 8

    load(session, shelf.black_c, 1, at("18:14"))

    assert [shown(session, one)[-1] for one in (shelf.black_a, shelf.black_b, shelf.black_c)] == [
        0,
        8,
        0,
    ]


def test_c22_the_number_was_wrong_is_an_anchor(session: Session, shelf: Shelf) -> None:
    done = over(running(from_slot(1)))
    tell(session, done)
    spools.adjust_spool(
        session,
        OWNER,
        shelf.black_a,
        NewAdjustment(EntryKind.CORRECTION, D(180), occurred_at=WEIGHED_AFTER),
    )
    confirm(session, done, used(shelf.black_a, "12.7", 1))
    now = free(session, shelf.black_a)

    assert (now.net_g, now.certainty) == figures(180, "rough")
