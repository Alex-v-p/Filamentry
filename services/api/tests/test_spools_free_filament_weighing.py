"""Weighings during and after a print, and an end nobody saw (D4 "Numbers", criteria 29 to 39)."""

from dataclasses import replace
from datetime import datetime

import pytest

from filamentry.spools.free_filament_types import (
    AmountCertainty,
    Anchor,
    FreeUnknownUntil,
    HoldPhase,
    PrintOnSpool,
    SpoolFacts,
)
from tests.test_spools_free_filament_support import (
    BLACK_A,
    BLACK_B,
    BLACK_E,
    LABEL,
    PLATE_PRINT,
    STARTED,
    WEIGHED_AFTER,
    WEIGHED_DURING,
    WHITE,
    at,
    ended,
    estimate,
    figures,
    free,
    g,
    holds_whole_spool,
    printing_plate,
    reweighed,
    running,
    typed,
    weighed,
)

# --- Weighed during or after a print --------------------------------------------------------------


def test_a_weighing_during_the_print_frees_nothing() -> None:
    answer = free(reweighed(BLACK_A, "188", WEIGHED_DURING), running())

    assert answer.certainty == AmountCertainty.AT_MOST
    assert (answer.net_g, answer.free_g, answer.new_plates_g) == figures(188, 14, 0)
    assert answer.is_upper_bound


def test_a_weighing_placed_before_the_start_is_exact_and_frees_nothing() -> None:
    answer = free(reweighed(BLACK_A, "188", STARTED), running())

    assert answer.certainty == AmountCertainty.MEASURED
    assert (answer.net_g, answer.new_plates_g) == figures(188, 0)


@pytest.mark.parametrize("anchor", [weighed, typed])
def test_a_weighing_after_the_print_frees_the_spool(anchor) -> None:  # type: ignore[no-untyped-def]
    spool = replace(BLACK_A, anchor=anchor("188", WEIGHED_AFTER))

    answer = free(spool, ended())

    assert (answer.net_g, answer.free_g, answer.new_plates_g) == figures(188, 14, 14)
    assert not holds_whole_spool(answer)


def test_a_weighing_whose_order_is_unknown_leaves_the_old_amount_as_the_most() -> None:
    not_sure = running(uncounted_weighing_at=WEIGHED_DURING)

    answer = free(BLACK_A, not_sure)

    assert answer.certainty == AmountCertainty.AT_MOST
    assert (answer.net_g, answer.free_g, answer.new_plates_g) == figures(192, 18, 0)
    assert free(SpoolFacts(None), not_sure).certainty == AmountCertainty.UNKNOWN


@pytest.mark.parametrize(
    ("saved_at", "certainty"),
    [
        pytest.param("18:15", AmountCertainty.MEASURED, id="answers the question"),
        pytest.param("18:10", AmountCertainty.AT_MOST, id="was there already"),
    ],
)
def test_a_weighing_before_the_start_against_one_that_is_not_counted(
    saved_at: str, certainty: AmountCertainty
) -> None:
    """ "I'm not sure" was saved at 18:12; 190 g "Before the print started" after or before it."""
    not_sure = running(uncounted_weighing_at=WEIGHED_DURING)
    before_start = Anchor(g("190"), placed_at=STARTED, read_at=at(saved_at))

    answer = free(replace(BLACK_A, anchor=before_start), not_sure)

    assert (answer.certainty, answer.net_g, answer.new_plates_g) == figures(certainty, 190, 0)


@pytest.mark.parametrize(
    ("spool", "label", "net_g", "reserved_g", "new_g", "short_g"),
    [
        (BLACK_B, "Plate 06", "90", "150", "0", "0"),
        (BLACK_A, "Plate 01", "176", "174", "2", "0"),
        (BLACK_A, "Plate 01", "140", "174", "0", "7"),
    ],
)
def test_weighed_during_a_print_with_a_reservation(
    spool: SpoolFacts, label: str, net_g: str, reserved_g: str, new_g: str, short_g: str
) -> None:
    """Criteria 36 and 37: short compares with the other reservations only."""
    halfway = reweighed(printing_plate(spool, label), net_g, WEIGHED_DURING)

    while_printing = free(halfway, running(PLATE_PRINT, is_estimated=True))
    after_it = free(halfway, ended(PLATE_PRINT, is_estimated=True))

    for answer in (while_printing, after_it):
        assert answer.certainty == AmountCertainty.AT_MOST
        assert answer.reserved_g == g(reserved_g)
        assert answer.free_g is None
        assert answer.expected_left_g is None
        assert answer.new_plates_g == g(new_g)
        assert answer.short_g == g(short_g)
        assert answer.short_is_at_least == (g(short_g) > 0)

    assert while_printing.free_unknown_until == FreeUnknownUntil.PRINT_ENDS
    assert after_it.free_unknown_until == FreeUnknownUntil.PRINT_CONFIRMED


def test_weighed_during_a_print_with_a_linked_estimate() -> None:
    linked = running(is_estimated=True, estimates=(estimate("27", "21.54"),))

    answer = free(reweighed(BLACK_E, "490", WEIGHED_DURING), linked)

    assert answer.free_unknown_until == FreeUnknownUntil.PRINT_ENDS
    assert answer.new_plates_g == 463


def test_a_reservation_already_in_the_weighing_stays_listed_but_no_longer_counts() -> None:
    """Criterion 27: plate 06 failed, Black B weighed at 114 g, not confirmed yet."""
    spool = reweighed(printing_plate(BLACK_B, "Plate 06"), "114", WEIGHED_AFTER)

    answer = free(spool, ended(PLATE_PRINT, is_estimated=True))

    assert (answer.listed_g, answer.reserved_g) == figures(150, 0)
    assert answer.free_g == answer.new_plates_g == 114
    assert answer.expected_left_g == 114
    assert [hold.counts for hold in answer.holds] == [False]


def test_weighed_empty_during_a_print_of_the_plan_expects_nothing_yet() -> None:
    """Nothing is free for sure, but what is short depends on what this print still needs."""
    spool = reweighed(printing_plate(BLACK_A, "Plate 01"), "0", WEIGHED_DURING)

    answer = free(spool, running(PLATE_PRINT, is_estimated=True))

    assert (answer.free_g, answer.new_plates_g, answer.short_g) == figures(0, 0, 147)
    assert answer.expected_left_g is None


# --- An end nobody saw --------------------------------------------------------------------------

WEIGHED_1830 = at("18:30")


def end_not_seen(
    *, seen_running_until: datetime = at("18:21"), ended_by: datetime | None = None
) -> PrintOnSpool:
    return PrintOnSpool(
        LABEL,
        "Two-tone label",
        STARTED,
        seen_running_until,
        ended_by,
        said_ended_before=WEIGHED_1830,
    )


def test_an_end_nobody_saw_counts_as_still_running() -> None:
    lost = replace(end_not_seen(), said_ended_before=None)

    answer = free(reweighed(BLACK_A, "188", WEIGHED_1830), lost)

    assert (answer.certainty, answer.new_plates_g) == figures(AmountCertainty.AT_MOST, 0)
    assert answer.holds[-1].phase == HoldPhase.RUNNING


def test_an_end_somewhere_around_the_weighing_waits_for_the_answer() -> None:
    in_a_gap = replace(end_not_seen(ended_by=at("18:52")), said_ended_before=None)

    answer = free(reweighed(BLACK_A, "188", WEIGHED_1830), in_a_gap)

    assert (answer.certainty, answer.new_plates_g) == figures(AmountCertainty.AT_MOST, 0)


@pytest.mark.parametrize("ended_by", [None, at("18:52")])
def test_after_it_ended_frees_this_spool_only(ended_by: datetime | None) -> None:
    answered = end_not_seen(ended_by=ended_by)

    black_a = free(reweighed(BLACK_A, "188", WEIGHED_1830), answered)
    white = free(WHITE, replace(answered, said_ended_before=None))

    assert black_a.certainty == AmountCertainty.MEASURED
    assert (black_a.net_g, black_a.free_g, black_a.new_plates_g) == figures(188, 14, 14)
    assert white.new_plates_g == 0


@pytest.mark.parametrize("ended_by", [None, at("18:52")])
def test_after_it_ended_is_refuted_when_the_print_ran_on(ended_by: datetime | None) -> None:
    """Criterion 39: later seen printing, or a reported end after the weighing."""
    ran_on = end_not_seen(seen_running_until=at("18:52"), ended_by=ended_by)

    answer = free(reweighed(BLACK_A, "188", WEIGHED_1830), ran_on)

    assert (answer.certainty, answer.net_g) == figures(AmountCertainty.AT_MOST, 188)
    assert answer.new_plates_g == 0


def test_an_unknown_start_counts_as_perhaps_before_the_weighing() -> None:
    assert free(BLACK_A, running(began_at=None)).is_upper_bound
