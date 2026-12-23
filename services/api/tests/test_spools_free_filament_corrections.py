"""Confirmed prints that are corrected, moved, linked, logged by hand or undone.

The numbers of the routes are those of D6 "Every route of the grams".
"""

from dataclasses import replace

import pytest

from filamentry.spools.free_filament import confirmed_on_other_spools, with_print
from filamentry.spools.free_filament_types import HoldPhase, PlannedHold, SpoolFacts
from tests.test_spools_free_filament_support import (
    BLACK_A,
    BLACK_C,
    BLACK_E,
    LABEL,
    PLATE_PRINT,
    WEIGHED_AFTER,
    confirmed,
    ended,
    estimate,
    figures,
    free,
    g,
    holds_whole_spool,
    plate,
    printing_plate,
    reweighed,
    total,
    weighed,
)

A_183 = printing_plate(replace(BLACK_A, anchor=weighed("183")), "Plate 01")

OPEN = ended(PLATE_PRINT, is_estimated=True)
KNOWN = replace(OPEN, used=(total("21.54"),))
UNKNOWN = replace(OPEN, used=(total(None),))


def test_route_18_a_plate_of_the_plan_logged_by_hand() -> None:
    """Plate 03 (41.71 g, 49 g reserved) and the other white plates (516 g) on White, 584 g."""
    others = plate("Other white plates", "516", "478.29")
    white = SpoolFacts(
        weighed("584"),
        planned=(plate("Plate 03", "49", "41.71", print_id=PLATE_PRINT), others),
    )

    answer = free(white, confirmed(total("41.71"), print_id=PLATE_PRINT))

    assert (answer.net_g, answer.reserved_g) == (g("542.29"), g("516"))
    assert answer.free_g == answer.new_plates_g == g("26.29")
    assert [hold.label for hold in answer.holds] == ["Other white plates"]


def test_route_25_moving_the_grams_to_another_spool() -> None:
    settled = with_print(BLACK_A, confirmed(total("9")))

    moved_from = free(confirmed_on_other_spools(settled, LABEL))
    moved_to = free(BLACK_C, confirmed(total(None)))

    assert (moved_from.net_g, moved_from.new_plates_g) == figures(192, 18)
    assert (moved_to.net_g, moved_to.is_upper_bound, moved_to.new_plates_g) == figures(176, True, 0)


# --- Route 26: known grams become "Don't know yet" ------------------------------------------------


def test_route_26_the_ended_reservation_does_not_come_back() -> None:
    settled = with_print(A_183, KNOWN)

    before = free(settled)
    after = free(settled, UNKNOWN)

    assert (before.net_g, before.reserved_g) == (g("161.46"), g("147"))
    assert (after.net_g, after.is_upper_bound, after.new_plates_g) == figures(183, True, 0)
    assert (after.reserved_g, after.listed_g) == figures(147, 147)
    assert [hold.label for hold in after.holds if hold.grams is not None] == ["Rear sleeve"]
    assert holds_whole_spool(after)


def test_the_first_answer_dont_know_yet_keeps_the_reservation() -> None:
    """Route 4, and the same answer saved twice."""
    once = with_print(with_print(A_183, OPEN), UNKNOWN)

    assert free(once).reserved_g == 174
    assert with_print(once, UNKNOWN) == once


def test_route_26_saved_twice_or_corrected_back() -> None:
    corrected = with_print(with_print(A_183, KNOWN), UNKNOWN)

    assert with_print(corrected, UNKNOWN) == corrected
    assert free(corrected, KNOWN) == free(A_183, KNOWN)


def test_route_26_on_a_spool_weighed_after_the_print() -> None:
    corrected = with_print(with_print(reweighed(A_183, "161", WEIGHED_AFTER), KNOWN), UNKNOWN)

    answer = free(corrected)
    weighing_undone = free(replace(corrected, anchor=A_183.anchor))

    assert (answer.net_g, answer.reserved_g, answer.new_plates_g) == figures(161, 147, 14)
    assert (weighing_undone.reserved_g, weighing_undone.new_plates_g) == figures(147, 0)


def test_route_26_for_a_plate_held_by_its_estimate_on_another_spool() -> None:
    linked = replace(OPEN, estimates=(estimate("27", "21.54"),))
    known = replace(linked, used=(total("21.54"),))
    unknown = replace(linked, used=(total(None),))

    assert free(BLACK_C, linked, unknown).reserved_g == 162 + 27
    assert free(BLACK_C, linked, known, unknown).reserved_g == 162


def test_route_35_undoing_brings_the_reservation_back_also_after_a_correction() -> None:
    undone = with_print(with_print(with_print(A_183, KNOWN), UNKNOWN), OPEN)

    assert (free(undone).net_g, free(undone).reserved_g) == figures(183, 174)
    assert free(undone, UNKNOWN).reserved_g == 174


# --- Two colours of one print on one spool --------------------------------------------------------


def two_colours() -> SpoolFacts:
    """27 g is reserved for colour 1 and 14 g for colour 2."""
    first = plate("Plate 01", "27", "21.54", print_id=PLATE_PRINT)
    second = PlannedHold(first.planned_run_id, 2, "Plate 01", g("14"), g("10"), PLATE_PRINT)

    return replace(BLACK_E, planned=(first, second))


@pytest.mark.parametrize(
    ("first_g", "second_g", "net_g", "reserved_g", "new_g"),
    [
        ("20", None, "480", "14", "0"),
        (None, "9", "491", "27", "0"),
        ("20", "9", "471", "0", "471"),
        (None, None, "500", "41", "0"),
    ],
)
def test_route_30_each_colour_ends_its_own_reservation(
    first_g: str | None, second_g: str | None, net_g: str, reserved_g: str, new_g: str
) -> None:
    answer = free(
        two_colours(),
        replace(OPEN, used=(total(first_g, channel=1), total(second_g, channel=2))),
    )

    assert (answer.net_g, answer.reserved_g) == (g(net_g), g(reserved_g))
    assert answer.new_plates_g == g(new_g)


def test_correcting_one_colour_leaves_the_open_reservation_of_the_other() -> None:
    first_known = replace(OPEN, used=(total("20", channel=1), total(None, channel=2)))
    both_unknown = replace(OPEN, used=(total(None, channel=1), total(None, channel=2)))

    answer = free(two_colours(), first_known, both_unknown)

    assert (answer.net_g, answer.reserved_g, answer.new_plates_g) == figures(500, 14, 0)
    assert {hold.phase for hold in answer.holds} == {HoldPhase.GRAMS_UNKNOWN}
