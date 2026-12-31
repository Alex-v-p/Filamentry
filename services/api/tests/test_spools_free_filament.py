"""The amount of a spool, how sure it is, and what a plan and its prints hold (D4 "Numbers")."""

from datetime import timedelta

import pytest

from filamentry.spools.free_filament_types import (
    AmountCertainty,
    Anchor,
    Change,
    HeldAs,
    HoldPhase,
    PlannedHold,
    PrintOnSpool,
    SpoolFacts,
    UsedStretch,
)
from tests.test_spools_free_filament_support import (
    BLACK_A,
    BLACK_B,
    BLACK_C,
    BLACK_D,
    BLACK_E,
    MORNING,
    NOW,
    OTHER_PRINT,
    PLATE_06,
    PLATE_PRINT,
    STARTED,
    WEIGHED_AFTER,
    WHITE,
    at,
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
    running,
    total,
    typed,
    weighed,
)

# --- The plan -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("spool", "net_g", "reserved_g", "free_g"),
    [
        (BLACK_A, "192", "174", "18"),
        (BLACK_B, "158", "150", "8"),
        (BLACK_C, "176", "162", "14"),
        (BLACK_D, "164", "158", "6"),
        (WHITE, "584", "565", "19"),
    ],
)
def test_an_accepted_plan_holds_its_reservations(
    spool: SpoolFacts, net_g: str, reserved_g: str, free_g: str
) -> None:
    answer = free(spool)

    assert (answer.net_g, answer.reserved_g) == (g(net_g), g(reserved_g))
    assert answer.free_g == answer.new_plates_g == g(free_g)
    assert answer.short_g == 0
    assert not answer.is_upper_bound
    assert answer.certainty == AmountCertainty.MEASURED


def test_expected_left_uses_the_estimates_without_their_margin() -> None:
    assert free(BLACK_A).expected_left_g == g("37.32")  # 192 - 21.54 - 133.14


def test_a_shortage_is_named_and_free_never_goes_below_zero() -> None:
    answer = free(reweighed(BLACK_B, "138", WEIGHED_AFTER))

    assert (answer.free_g, answer.new_plates_g) == figures(0, 0)
    assert answer.short_g == 12
    assert not answer.short_is_at_least


# --- States of an amount ------------------------------------------------------------------------

THREW_AWAY_10 = Change(g("-10"), at("12:00"))
OLD = NOW - timedelta(days=30, minutes=1)
JUST_NOT_OLD = NOW - timedelta(days=30)


@pytest.mark.parametrize(
    ("spool", "certainty", "net_g"),
    [
        (SpoolFacts(None), AmountCertainty.UNKNOWN, None),
        (SpoolFacts(weighed("8"), (THREW_AWAY_10,)), AmountCertainty.PROBABLY_EMPTY, "-2"),
        (SpoolFacts(weighed("10"), (THREW_AWAY_10,)), AmountCertainty.PROBABLY_EMPTY, "0"),
        (SpoolFacts(weighed("0")), AmountCertainty.MEASURED, "0"),
        (SpoolFacts(typed("0")), AmountCertainty.ROUGH, "0"),
        (SpoolFacts(typed("500", OLD)), AmountCertainty.ROUGH, "500"),
        (SpoolFacts(weighed("192", OLD)), AmountCertainty.OLD_READING, "192"),
        (SpoolFacts(weighed("192", JUST_NOT_OLD)), AmountCertainty.MEASURED, "192"),
        (SpoolFacts(weighed("192"), (THREW_AWAY_10,)), AmountCertainty.MEASURED, "182"),
    ],
)
def test_states_of_an_amount(
    spool: SpoolFacts, certainty: AmountCertainty, net_g: str | None
) -> None:
    answer = free(spool)

    assert answer.certainty == certainty
    assert answer.net_g == (None if net_g is None else g(net_g))


def test_only_an_accepted_slicer_estimate_makes_the_amount_estimated() -> None:
    accepted = free(BLACK_E, confirmed(total("21.54", is_estimate=True)))
    typed_grams = free(BLACK_E, confirmed(total("21.54")))
    since_weighed = free(
        reweighed(BLACK_E, "478", WEIGHED_AFTER), confirmed(total("21.54", is_estimate=True))
    )

    assert accepted.certainty == AmountCertainty.ESTIMATED
    assert accepted.estimated_since_g == g("21.54")
    assert typed_grams.certainty == AmountCertainty.MEASURED
    assert since_weighed.certainty == AmountCertainty.MEASURED
    assert since_weighed.estimated_since_g == 0


def test_an_unknown_amount_leaves_everything_that_depends_on_it_unknown() -> None:
    answer = free(SpoolFacts(None, planned=(PLATE_06,)), running())

    assert answer.reserved_g == 150
    assert answer.net_g is None
    assert answer.free_g is None
    assert answer.new_plates_g is None
    assert answer.short_g is None
    assert answer.expected_left_g is None


def test_a_probably_empty_spool_is_short_for_all_its_plates() -> None:
    answer = free(SpoolFacts(weighed("8"), (THREW_AWAY_10,), planned=(PLATE_06,)))

    assert answer.short_g == 150  # counted from 0, not from -2
    assert (answer.free_g, answer.new_plates_g) == figures(0, 0)
    assert answer.expected_left_g is None


def test_a_spool_weighed_as_empty_is_short_by_a_known_amount() -> None:
    """0 g that was weighed isn't "Probably empty": 0 - 135.23 is shown as "136 g short"."""
    answer = free(SpoolFacts(weighed("0"), planned=(PLATE_06,)))

    assert answer.certainty == AmountCertainty.MEASURED
    assert (answer.short_g, answer.free_g) == figures(150, 0)
    assert answer.expected_left_g == g("-135.23")


def test_filament_added_to_an_amount_below_zero() -> None:
    added = Change(g("100"), at("13:00"))

    assert free(SpoolFacts(weighed("8"), (THREW_AWAY_10, added))).net_g == 98


def test_undoing_an_older_change_leaves_a_later_weighing_as_it_is() -> None:
    weighed_later = weighed("187", at("09:00", days=1))

    assert free(SpoolFacts(weighed_later, (THREW_AWAY_10,))).net_g == 187
    assert free(SpoolFacts(weighed_later)).net_g == 187
    assert free(SpoolFacts(weighed("192"), (THREW_AWAY_10,))).net_g == 182


# --- A print that isn't confirmed ---------------------------------------------------------------


@pytest.mark.parametrize("on_spool", [running(), ended()])
def test_a_print_without_an_estimate_holds_the_whole_spool(on_spool: PrintOnSpool) -> None:
    answer = free(BLACK_A, on_spool)

    # The figures stay as calculated until the print is confirmed (criterion 1).
    assert (answer.net_g, answer.reserved_g, answer.free_g) == figures(192, 174, 18)
    assert answer.expected_left_g == g("37.32")
    assert answer.new_plates_g == 0
    assert holds_whole_spool(answer)


def test_the_sample_label_holds_both_its_spools_and_no_other() -> None:
    """D1: at 18:16 the label prints from Black A and White; the rest keeps 8, 14 and 6 g free."""
    label = running()

    assert [free(spool, label).new_plates_g for spool in (BLACK_A, WHITE)] == [0, 0]
    assert [free(spool, label).free_g for spool in (BLACK_A, WHITE)] == [18, 19]
    assert [free(spool).new_plates_g for spool in (BLACK_B, BLACK_C, BLACK_D)] == [8, 14, 6]


def test_the_sample_label_holds_its_spools_without_a_plan_too() -> None:
    answers = [free(SpoolFacts(weighed(net_g)), running()) for net_g in ("192", "584")]

    assert [answer.free_g for answer in answers] == [192, 584]
    assert [answer.new_plates_g for answer in answers] == [0, 0]


@pytest.mark.parametrize("state", [running, ended])
def test_a_linked_estimate_holds_only_that_estimate(state) -> None:  # type: ignore[no-untyped-def]
    linked = state(is_estimated=True, estimates=(estimate("27", "21.54"),))

    black_a = free(BLACK_A, linked)
    black_e = free(BLACK_E, linked)

    assert (black_a.reserved_g, black_a.short_g, black_a.new_plates_g) == figures(201, 9, 0)
    assert (black_e.reserved_g, black_e.free_g, black_e.new_plates_g) == figures(27, 473, 473)
    assert not holds_whole_spool(black_e)
    assert black_e.holds[0].held_as == HeldAs.LINKED_ESTIMATE


def test_an_estimate_holds_per_colour_and_adds_nothing_to_a_reserved_colour() -> None:
    spool = printing_plate(BLACK_A, "Plate 01")  # reserved for colour 1
    both_colours = running(
        PLATE_PRINT, is_estimated=True, estimates=(estimate("27", "21.54"), estimate("9", "5", 2))
    )

    assert free(spool, both_colours).reserved_g == 174 + 9


def test_an_estimate_that_is_missing_holds_the_whole_spool() -> None:
    assert holds_whole_spool(free(BLACK_E, running(is_estimated=True)))


def test_a_plate_of_the_plan_is_held_by_its_own_reservation() -> None:
    spool = printing_plate(BLACK_A, "Plate 01")

    answer = free(spool, running(PLATE_PRINT, is_estimated=True))

    assert (answer.reserved_g, answer.free_g, answer.new_plates_g) == figures(174, 18, 18)
    assert {hold.phase for hold in answer.holds} == {HoldPhase.PLANNED, HoldPhase.RUNNING}


def test_a_plate_without_a_current_estimate_also_holds_the_whole_spool() -> None:
    answer = free(printing_plate(BLACK_A, "Plate 01"), running(PLATE_PRINT))

    assert (answer.reserved_g, answer.free_g, answer.new_plates_g) == figures(174, 18, 0)


def test_a_plate_printed_from_another_spool_is_held_on_both() -> None:
    """Criterion 51: plate 01, reserved on Black A, prints from Black C or Black E."""
    linked = running(PLATE_PRINT, is_estimated=True, estimates=(estimate("27", "21.54"),))

    planned_spool = free(printing_plate(BLACK_A, "Plate 01"))
    black_c = free(BLACK_C, linked)
    full_spool = free(SpoolFacts(weighed("1000")), linked)
    not_sliced_yet = free(SpoolFacts(weighed("1000")), running(PLATE_PRINT))

    assert planned_spool.reserved_g == 174
    assert HoldPhase.ON_ANOTHER_SPOOL in {hold.phase for hold in planned_spool.holds}
    assert (black_c.reserved_g, black_c.short_g) == figures(189, 13)
    assert (full_spool.reserved_g, full_spool.new_plates_g) == figures(27, 973)
    assert not_sliced_yet.new_plates_g == 0


def test_several_prints_and_plates_on_one_spool_add_up() -> None:
    linked = ended(is_estimated=True, estimates=(estimate("27", "21.54"),))
    second = running(OTHER_PRINT, is_estimated=True, estimates=(estimate("14", "10"),))
    unknown = running(OTHER_PRINT)
    spool = SpoolFacts(weighed("500"), planned=BLACK_A.planned)

    assert free(spool, linked, second).reserved_g == 174 + 27 + 14
    assert free(spool, linked, second).new_plates_g == 285
    assert free(spool, linked, unknown).new_plates_g == 0


# --- Input that cannot be right -------------------------------------------------------------------


def test_facts_that_would_be_counted_wrong_are_refused() -> None:
    with pytest.raises(ValueError, match="once per spool"):
        SpoolFacts(weighed("192"), prints=(running(), ended()))

    with pytest.raises(ValueError, match="known spool"):
        ended(is_certain=False, used=(total("6"),))

    with pytest.raises(ValueError, match="needs a line"):
        ended(used=())

    with pytest.raises(ValueError, match="less than 0"):
        ended(used=(UsedStretch(g("-1"), STARTED, None),))


def test_waste_that_is_missing_is_reported_for_the_amount_that_lacks_it() -> None:
    without_waste = UsedStretch(g("2.1"), STARTED, at("18:40"), True, waste_missing=True)
    planned = PlannedHold(PLATE_06.planned_run_id, 1, "Plate 06", g("150"), g("135"), None, True)

    used = free(BLACK_E, confirmed(without_waste))
    reserved = free(SpoolFacts(Anchor(g("500"), MORNING, MORNING), planned=(planned,)))
    weighed_since = free(reweighed(BLACK_E, "498", WEIGHED_AFTER), confirmed(without_waste))

    assert (used.amount_misses_waste, used.reserved_misses_waste) == (True, False)
    assert (reserved.amount_misses_waste, reserved.reserved_misses_waste) == (False, True)
    assert not weighed_since.amount_misses_waste


def test_a_plate_that_holds_nothing_known_keeps_its_own_row() -> None:
    answer = free(SpoolFacts(weighed("100"), planned=(plate("Plate 02", "5", "1"),)))

    assert [(hold.label, hold.grams, hold.phase) for hold in answer.holds] == [
        ("Plate 02", g("5"), HoldPhase.PLANNED)
    ]
