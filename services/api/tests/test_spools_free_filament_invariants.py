"""What always holds for free filament, over every combination of weighing, use and hold."""

from dataclasses import replace
from decimal import Decimal
from itertools import permutations, product

from filamentry.spools.free_filament import what_is_free, with_print
from filamentry.spools.free_filament_types import (
    Change,
    HeldAs,
    HoldPhase,
    SpoolFacts,
)
from tests.test_spools_free_filament_support import (
    BLACK_A,
    BLACK_E,
    LABEL,
    NOW,
    OTHER_PRINT,
    PLATE_PRINT,
    REAR_SLEEVE,
    WEIGHED_AFTER,
    WEIGHED_DURING,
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
    split,
    total,
    weighed,
)

A_188_DURING = reweighed(BLACK_A, "188", WEIGHED_DURING)
# --- Always true ----------------------------------------------------------------------------------

ANCHORS = (
    None,
    weighed("188.125"),
    weighed("188.125", WEIGHED_DURING),
    weighed("188.125", WEIGHED_AFTER),
    weighed("0"),
)
USES = (
    None,
    (total("9.5"),),
    (total("300"),),
    (total(None),),
    split("4", "5.375"),
    split(None, "5"),
    (total("9.5", channel=1), total(None, channel=2)),
    (replace(total(None), reservation_ended=True),),
)
SHAPES: tuple[dict[str, object], ...] = (
    {},
    {"is_estimated": True},
    {"is_estimated": True, "estimates": (estimate("27", "21.54", 2),)},
    {"uncounted_weighing_at": WEIGHED_DURING},
)


def every_combination() -> list[SpoolFacts]:
    planned = (REAR_SLEEVE, plate("Plate 01", "27", "21.54", print_id=PLATE_PRINT))
    other = ended(OTHER_PRINT, is_estimated=True, estimates=(estimate("5", "1"),))

    return [
        SpoolFacts(
            anchor,
            (Change(g("-3.001"), at("12:00")),),
            planned,
            (state(PLATE_PRINT, used=used, **shape), other),
        )
        for anchor, used, shape, state in product(ANCHORS, USES, SHAPES, (running, ended))
    ]


def test_free_is_never_negative_nor_more_than_there_is() -> None:
    for spool in every_combination():
        answer = what_is_free(spool, now=NOW)

        if answer.net_g is None:
            assert answer.new_plates_g is None
            continue

        there_is = max(answer.net_g, Decimal(0))

        assert answer.new_plates_g is not None
        assert 0 <= answer.new_plates_g <= there_is
        assert answer.free_g is None or answer.new_plates_g <= answer.free_g <= there_is
        assert (answer.free_g is None) == (answer.free_unknown_until is not None)

        exponent = answer.net_g.as_tuple().exponent

        assert isinstance(exponent, int)
        assert exponent >= -3


def test_what_is_unknown_always_has_a_named_hold() -> None:
    for spool in every_combination():
        answer = what_is_free(spool, now=NOW)

        if answer.free_unknown_until is not None:
            phases = {hold.phase for hold in answer.holds}

            assert phases - {HoldPhase.PLANNED}
            assert answer.is_upper_bound


def test_the_order_of_the_facts_changes_nothing() -> None:
    planned = printing_plate(BLACK_A, "Plate 01").planned
    changes = (Change(g("-3"), at("12:00")), Change(g("5"), at("13:00")))
    prints = (
        ended(is_estimated=True, estimates=(estimate("27", "21.54"), estimate("9", "5", 2))),
        running(PLATE_PRINT, is_estimated=True),
        confirmed(total("9"), print_id=OTHER_PRINT),
    )
    answers = {
        what_is_free(SpoolFacts(BLACK_E.anchor, changes[::step], planned[::step], ordered), now=NOW)
        for ordered in permutations(prints)
        for step in (1, -1)
    }

    assert len(answers) == 1


def test_a_held_total_is_named_with_its_grams() -> None:
    answer = free(A_188_DURING, confirmed(total("9")))

    [held] = [hold for hold in answer.holds if hold.held_as == HeldAs.UNSPLIT_TOTAL]

    assert (held.print_id, held.grams, held.phase) == figures(LABEL, 9, HoldPhase.CONFIRMED)
    assert not holds_whole_spool(answer)


def test_the_same_confirmation_twice_changes_nothing() -> None:
    once = with_print(BLACK_A, confirmed(total("9")))

    assert with_print(once, confirmed(total("9"))) == once
