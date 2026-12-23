"""What confirming, correcting or not yet knowing a print frees.

D4 "What confirming a print frees" and "Slots", D6 "Every route of the grams". The numbers of the
routes are those of D6's table.
"""

from dataclasses import replace

import pytest

from filamentry.spools.free_filament import confirmed_on_other_spools, with_print
from filamentry.spools.free_filament_types import (
    AmountCertainty,
    FreeUnknownUntil,
    HoldPhase,
    PrintOnSpool,
    SpoolFacts,
    UsedStretch,
)
from tests.test_spools_free_filament_support import (
    BLACK_A,
    BLACK_B,
    BLACK_C,
    BLACK_D,
    ENDED,
    LABEL,
    OTHER_PRINT,
    PLATE_PRINT,
    REAR_SLEEVE,
    WEIGHED_AFTER,
    WEIGHED_DURING,
    WHITE,
    at,
    confirmed,
    ended,
    estimate,
    figures,
    free,
    g,
    printing_plate,
    reweighed,
    running,
    split,
    total,
    weighed,
)

A_188_DURING = reweighed(BLACK_A, "188", WEIGHED_DURING)
B_PRINTED = printing_plate(BLACK_B, "Plate 06")
B_90_DURING = reweighed(B_PRINTED, "90", WEIGHED_DURING)


def plate_print(*used: UsedStretch) -> PrintOnSpool:
    return confirmed(*used, print_id=PLATE_PRINT, is_estimated=True)


# --- The table "What confirming a print frees" --------------------------------------------------


@pytest.mark.parametrize(
    ("spool", "on_spool", "net_g", "reserved_g", "free_g"),
    [
        (B_90_DURING, plate_print(*split("68", "67.23")), "22.77", "0", "22.77"),
        (A_188_DURING, confirmed(*split("4", "5")), "183", "174", "9"),
        # "Used after 18:12" is enough: what went before it is in the weighing.
        (A_188_DURING, confirmed(*split(None, "5")), "183", "174", "9"),
        # The last counted weighing was before the print: the total is the part.
        (BLACK_A, confirmed(total("9")), "183", "174", "9"),
        # It was after the print: the part is 0, also when the total is unknown.
        (reweighed(BLACK_A, "183", WEIGHED_AFTER), confirmed(total("9")), "183", "174", "9"),
        (reweighed(BLACK_A, "183", WEIGHED_AFTER), confirmed(total(None)), "183", "174", "9"),
    ],
)
def test_the_part_after_the_weighing_is_known(
    spool: SpoolFacts, on_spool: PrintOnSpool, net_g: str, reserved_g: str, free_g: str
) -> None:
    answer = free(spool, on_spool)

    assert (answer.net_g, answer.reserved_g) == (g(net_g), g(reserved_g))
    assert answer.free_g == answer.new_plates_g == g(free_g)
    assert not answer.is_upper_bound


@pytest.mark.parametrize(
    ("spool", "on_spool", "net_g", "reserved_g", "new_g"),
    [
        (B_90_DURING, plate_print(total("135.23")), "90", "0", "0"),
        (A_188_DURING, confirmed(total("9")), "188", "174", "5"),
    ],
)
def test_only_the_total_is_known(
    spool: SpoolFacts, on_spool: PrintOnSpool, net_g: str, reserved_g: str, new_g: str
) -> None:
    """Criteria 42 and 43: the print's own reservation ends, its whole total stays held."""
    answer = free(spool, on_spool)

    assert answer.certainty == AmountCertainty.AT_MOST
    assert (answer.net_g, answer.reserved_g) == (g(net_g), g(reserved_g))
    assert answer.free_g is None
    assert answer.free_unknown_until == FreeUnknownUntil.WEIGHED
    assert answer.expected_left_g is None
    assert answer.new_plates_g == g(new_g)
    assert answer.short_g == 0


@pytest.mark.parametrize(
    ("spool", "net_g", "reserved_g"),
    [(B_90_DURING, "90", "150"), (A_188_DURING, "188", "174"), (WHITE, "584", "565")],
)
def test_neither_is_known(spool: SpoolFacts, net_g: str, reserved_g: str) -> None:
    """Criterion 44. The print's own reservation stays listed, and isn't called a shortage."""
    print_id = PLATE_PRINT if spool is B_90_DURING else LABEL

    answer = free(spool, confirmed(total(None), print_id=print_id, is_estimated=True))

    assert answer.certainty == AmountCertainty.AT_MOST
    assert (answer.net_g, answer.reserved_g) == (g(net_g), g(reserved_g))
    assert answer.free_g is None
    assert answer.free_unknown_until == FreeUnknownUntil.WEIGHED
    assert answer.new_plates_g == 0
    assert answer.short_g == 0
    assert HoldPhase.GRAMS_UNKNOWN in {hold.phase for hold in answer.holds}


def test_unknown_grams_are_entered_or_weighed_later() -> None:
    """Criterion 44: 6 g for White gives 578 g left and 13 g free."""
    entered = free(WHITE, confirmed(total("6")))
    weighed_later = free(reweighed(WHITE, "578", WEIGHED_AFTER), confirmed(total(None)))

    for answer in (entered, weighed_later):
        assert (answer.net_g, answer.free_g, answer.new_plates_g) == figures(578, 13, 13)


def test_unknown_grams_after_a_later_weighing_end_the_reservation() -> None:
    """Criterion 45: Black B weighed at 114 g after plate 06, then "Don't know yet"."""
    answer = free(reweighed(B_PRINTED, "114", WEIGHED_AFTER), plate_print(total(None)))

    assert (answer.net_g, answer.free_g, answer.new_plates_g) == figures(114, 114, 114)
    assert answer.holds == ()


def test_several_prints_without_a_known_part_all_come_off_whole() -> None:
    second = confirmed(total("3"), print_id=OTHER_PRINT)
    second_unknown = confirmed(total(None), print_id=OTHER_PRINT)

    both_totals = free(A_188_DURING, confirmed(total("9")), second)
    one_unknown = free(A_188_DURING, confirmed(total("9")), second_unknown)

    assert (both_totals.net_g, both_totals.new_plates_g) == figures(188, 2)  # 188 - 9 - 3 - 174
    assert one_unknown.new_plates_g == 0


def test_a_total_of_zero_grams_leaves_nothing_unknown() -> None:
    answer = free(A_188_DURING, confirmed(total("0")))

    assert (answer.net_g, answer.free_g, answer.new_plates_g) == figures(188, 14, 14)
    assert not answer.is_upper_bound


def test_the_print_comes_off_the_old_amount_when_the_order_was_unknown() -> None:
    """The weighing that wasn't counted no longer matters once the grams are known."""
    known = free(BLACK_A, confirmed(total("9"), has_uncounted_weighing=True))
    unknown = free(BLACK_A, confirmed(total(None), has_uncounted_weighing=True))

    assert (known.net_g, known.is_upper_bound, known.new_plates_g) == figures(183, False, 9)
    assert (unknown.net_g, unknown.is_upper_bound, unknown.new_plates_g) == figures(192, True, 0)


# --- Nothing is stored: undoing ------------------------------------------------------------------


def test_undoing_the_weighing_works_everything_out_again() -> None:
    only_total = with_print(A_188_DURING, confirmed(total("9")))
    in_two_parts = with_print(A_188_DURING, confirmed(*split("4", "5")))
    first_part_unknown = with_print(A_188_DURING, confirmed(*split(None, "5")))

    for spool in (only_total, in_two_parts):
        answer = free(replace(spool, anchor=BLACK_A.anchor))

        assert (answer.net_g, answer.new_plates_g, answer.is_upper_bound) == figures(183, 9, False)

    unknown_again = free(replace(first_part_unknown, anchor=BLACK_A.anchor))

    assert (unknown_again.net_g, unknown_again.new_plates_g) == figures(187, 0)
    assert unknown_again.is_upper_bound


def test_undoing_a_weighing_after_the_print_brings_the_hold_back() -> None:
    weighed_after = with_print(reweighed(BLACK_A, "183", WEIGHED_AFTER), ended())

    assert free(weighed_after).new_plates_g == 9
    assert free(replace(weighed_after, anchor=BLACK_A.anchor)).new_plates_g == 0


def test_undoing_yes_opens_the_print_and_its_reservation_again() -> None:
    settled = with_print(reweighed(B_PRINTED, "114", WEIGHED_AFTER), plate_print(total("44")))
    undone = replace(
        with_print(settled, ended(PLATE_PRINT, is_estimated=True)), anchor=BLACK_B.anchor
    )

    assert (free(settled).listed_g, free(settled).free_g) == figures(0, 114)
    assert (free(undone).net_g, free(undone).reserved_g, free(undone).free_g) == figures(
        158, 150, 8
    )


# --- D6 "Every route of the grams" ----------------------------------------------------------------

A_183 = printing_plate(replace(BLACK_A, anchor=weighed("183")), "Plate 01")


@pytest.mark.parametrize(
    ("spool", "on_spool", "net_g", "reserved_g", "free_g"),
    [
        pytest.param(A_183, plate_print(total("21.54")), "161.46", "147", "14.46", id="1 good"),
        pytest.param(BLACK_A, confirmed(total("9")), "183", "174", "9", id="2 failed label"),
        pytest.param(B_PRINTED, plate_print(total("44")), "114", "0", "114", id="2 plate 06"),
        pytest.param(A_183, plate_print(total("240")), "-57", "147", "0", id="11 too much"),
        pytest.param(BLACK_A, confirmed(total("6")), "186", "174", "12", id="24, 37 changed"),
        pytest.param(BLACK_C, confirmed(total("3")), "173", "162", "11", id="37 second spool"),
        pytest.param(
            reweighed(BLACK_A, "180", WEIGHED_DURING),
            confirmed(*split("12", "6")),
            "174",
            "174",
            "0",
            id="27 part entered later",
        ),
    ],
)
def test_grams_come_off_once_and_end_the_reservation(
    spool: SpoolFacts, on_spool: PrintOnSpool, net_g: str, reserved_g: str, free_g: str
) -> None:
    answer = free(spool, on_spool)

    assert (answer.net_g, answer.reserved_g) == (g(net_g), g(reserved_g))
    assert answer.free_g == answer.new_plates_g == g(free_g)


def test_route_5_grams_under_an_unknown_result_are_booked_and_end_the_hold() -> None:
    """ "Don't know yet" is the result here, not the grams: the rule only sees the grams."""
    open_print = ended(PLATE_PRINT, is_estimated=True)

    before = free(A_183, open_print)
    after = free(A_183, open_print, replace(open_print, used=(total("21.54"),)))

    assert before.reserved_g == 174
    assert (after.net_g, after.reserved_g, after.free_g) == figures(g("161.46"), 147, g("14.46"))


@pytest.mark.parametrize(
    ("is_estimated", "new_g"), [pytest.param(True, "9", id="estimate"), (False, "0")]
)
def test_route_6_an_unknown_result_without_grams_books_nothing(
    is_estimated: bool, new_g: str
) -> None:
    answer = free(A_183, ended(PLATE_PRINT, is_estimated=is_estimated))

    assert (answer.net_g, answer.reserved_g, answer.new_plates_g) == figures(183, 174, g(new_g))


def test_route_9_confirmed_on_another_spool_ends_the_reservation_here() -> None:
    planned_spool = printing_plate(BLACK_A, "Plate 01")
    used_spool = confirmed(total("21.54"), print_id=PLATE_PRINT)

    assert free(planned_spool).reserved_g == 174
    assert free(confirmed_on_other_spools(planned_spool, PLATE_PRINT)).reserved_g == 147
    assert free(BLACK_C, used_spool).net_g == g("154.46")


def test_route_15_and_criterion_7_a_later_weighing_already_has_the_grams() -> None:
    answer = free(reweighed(B_PRINTED, "114", WEIGHED_AFTER), plate_print(total("44")))

    assert (answer.net_g, answer.listed_g, answer.free_g) == figures(114, 0, 114)


def test_route_16_the_total_is_more_than_what_is_left_over() -> None:
    answer = free(reweighed(BLACK_A, "180", WEIGHED_DURING), confirmed(total("18")))

    assert (answer.net_g, answer.new_plates_g) == figures(180, 0)  # 180 - 18 - 174 is below 0


def test_route_25_moving_the_grams_to_another_spool() -> None:
    settled = with_print(BLACK_A, confirmed(total("9")))

    moved_from = free(confirmed_on_other_spools(settled, LABEL))
    moved_to = free(BLACK_C, confirmed(total(None)))

    assert (moved_from.net_g, moved_from.new_plates_g) == figures(192, 18)
    assert (moved_to.net_g, moved_to.is_upper_bound, moved_to.new_plates_g) == figures(176, True, 0)


def test_route_26_changing_the_grams_to_unknown_after_the_reservation_ended() -> None:
    without_reservation = SpoolFacts(weighed("183"), planned=(REAR_SLEEVE,))
    unknown = confirmed(total(None), print_id=PLATE_PRINT)

    before = free(without_reservation, plate_print(total("21.54")))
    after = free(without_reservation, unknown)
    weighed_since = free(reweighed(without_reservation, "161", WEIGHED_AFTER), unknown)

    assert before.net_g == g("161.46")
    assert (after.net_g, after.is_upper_bound, after.new_plates_g) == figures(183, True, 0)
    assert (weighed_since.net_g, weighed_since.new_plates_g) == figures(161, 14)


def test_route_31_an_unlinked_print_no_longer_has_an_estimate() -> None:
    linked = free(A_183, ended(PLATE_PRINT, is_estimated=True))
    unlinked = free(replace(BLACK_A, anchor=weighed("183")), ended(PLATE_PRINT))

    assert (linked.reserved_g, linked.new_plates_g) == figures(174, 9)
    assert (unlinked.reserved_g, unlinked.new_plates_g) == figures(174, 0)


# --- Spool changed in the middle, and an unknown spool -------------------------------------------

SWAPPED = at("18:10")


def on_second_spool(**facts: object) -> PrintOnSpool:
    return ended(LABEL, **{"began_at": SWAPPED, **facts})


@pytest.mark.parametrize("estimates", [(), (estimate("27", "21.54"),)])
def test_a_swap_holds_both_spools_until_each_has_its_grams(estimates) -> None:  # type: ignore[no-untyped-def]
    """Criterion 49. An estimate is for both spools together, so it says nothing about either."""
    black_a = free(BLACK_A, ended(estimates=estimates))
    black_c = free(BLACK_C, on_second_spool(estimates=estimates))

    assert (black_a.free_g, black_a.reserved_g, black_a.new_plates_g) == figures(18, 174, 0)
    assert (black_c.free_g, black_c.reserved_g, black_c.new_plates_g) == figures(14, 162, 0)


def test_a_swap_during_a_plate_of_the_plan_keeps_its_reservation() -> None:
    answer = free(printing_plate(BLACK_A, "Plate 01"), running(PLATE_PRINT))

    assert (answer.reserved_g, answer.new_plates_g) == figures(174, 0)


def test_after_a_swap_each_spool_is_freed_on_its_own() -> None:
    since_swap = UsedStretch(None, SWAPPED, ENDED)

    black_a = free(BLACK_A, confirmed(total("6")))
    unknown = free(BLACK_C, on_second_spool(used=(since_swap,)))
    weighed_later = free(
        reweighed(BLACK_C, "173", WEIGHED_AFTER), on_second_spool(used=(since_swap,))
    )
    not_used = free(BLACK_C, on_second_spool(used=(replace(since_swap, grams=g("0")),)))

    assert (black_a.net_g, black_a.free_g, black_a.new_plates_g) == figures(186, 12, 12)
    assert (unknown.net_g, unknown.is_upper_bound, unknown.new_plates_g) == figures(176, True, 0)
    assert unknown.free_unknown_until == FreeUnknownUntil.WEIGHED
    assert (weighed_later.net_g, weighed_later.free_g) == figures(173, 11)
    assert (not_used.free_g, not_used.new_plates_g) == figures(14, 14)


def test_a_spool_weighed_before_it_went_into_the_slot_was_weighed_before_the_print() -> None:
    weighed_before_swap = reweighed(BLACK_C, "175", at("18:05"))

    answer = free(weighed_before_swap, on_second_spool())

    assert (answer.net_g, answer.is_upper_bound) == figures(175, False)


def test_an_unknown_spool_holds_every_candidate_whole() -> None:
    """Test clip prints from an unknown slot: Black B, C and D may be the one."""
    maybe = ended(is_certain=False, is_estimated=True, estimates=(estimate("27", "21.54"),))

    for candidate in (BLACK_B, BLACK_C, BLACK_D):
        answer = free(candidate, maybe)

        assert answer.new_plates_g == 0
        assert answer.reserved_g == free(candidate).reserved_g
        assert [hold.is_certain for hold in answer.holds if hold.grams is None] == [False]

    weighed_after = free(reweighed(BLACK_D, "164", WEIGHED_AFTER), maybe)

    assert weighed_after.new_plates_g == 6
