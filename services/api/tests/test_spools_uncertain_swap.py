"""The slot question uses the owner's facts and needs neither a database nor a clock."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest

from filamentry.spools.contracts import SlotKind, SlotStart
from filamentry.spools.logged_uses import spools_of_logged
from filamentry.spools.models import AttemptUsage, SettlementLine, SlotInterval, Spool
from filamentry.spools.print_contracts import KnownContent, PrintUse
from filamentry.spools.print_rows import PrintRows, stored_uses
from filamentry.spools.print_spools import PrintStretch, certain_spools

BLACK_A = UUID(int=1)
BLACK_C = UUID(int=2)
PRINTER = UUID(int=3)


def hour(value: int) -> datetime:
    return datetime(2026, 1, 15, value, tzinfo=UTC)


def interval(
    spool_id: UUID | None,
    start: int,
    end: int | None,
    *,
    channel: int = 1,
    given: SlotStart = SlotStart.ENTERED,
) -> SlotInterval:
    return SlotInterval(
        printer_id=PRINTER,
        slot_kind=SlotKind.FEEDER,
        channel=channel,
        spool_id=spool_id,
        loaded_from=hour(start),
        loaded_until=None if end is None else hour(end),
        start_given=given,
    )


@pytest.mark.parametrize(
    ("swap", "given", "other_slot_until", "ended", "candidates", "start_a"),
    [
        (9, SlotStart.ENTERED, None, 11, (BLACK_A,), 10),
        (11, SlotStart.UNKNOWN, None, 11, (BLACK_C, BLACK_A), 10),
        (12, SlotStart.UNKNOWN, None, 11, (BLACK_C, BLACK_A), 10),
        (12, SlotStart.UNKNOWN, None, None, (BLACK_C, BLACK_A), 10),
        (12, SlotStart.UNKNOWN, 11, 11, (BLACK_C,), None),
        (12, SlotStart.ENTERED, None, 11, (BLACK_C,), None),
        (9, SlotStart.UNKNOWN, None, 11, (BLACK_A,), 10),
    ],
)
@pytest.mark.parametrize("reverse", [False, True])
def test_plausible_use_is_bounded_by_owner_facts(
    swap: int,
    given: SlotStart,
    other_slot_until: int | None,
    ended: int | None,
    candidates: tuple[UUID, ...],
    start_a: int | None,
    *,
    reverse: bool,
) -> None:
    slots = [interval(BLACK_C, 8, swap), interval(BLACK_A, swap, None, given=given)]
    if other_slot_until:
        slots.append(interval(BLACK_A, 8, other_slot_until, channel=2))
    if reverse:
        slots.reverse()

    use = PrintUse(slot_kind=SlotKind.FEEDER, channel=1)
    stretch = PrintStretch(hour(10), hour(10), None if ended is None else hour(ended))
    stock = [Spool(id=spool_id) for spool_id in (BLACK_A, BLACK_C)]
    found = certain_spools(use, stretch, slots, stock, answered={BLACK_C})

    assert tuple(spool.spool_id for spool in found.spools) == candidates
    assert next((spool.began_at for spool in found.spools if spool.spool_id == BLACK_A), None) == (
        None if start_a is None else hour(start_a)
    )
    assert found.unanswered_swaps == ((BLACK_A,) if candidates == (BLACK_C, BLACK_A) else ())


def test_an_unknown_swap_overrides_an_estimate_until_a_time_places_it_outside_the_print() -> None:
    stock = [
        Spool(id=spool_id, material="PETG", colour_name="Black") for spool_id in (BLACK_A, BLACK_C)
    ]
    use = PrintUse(
        material="PETG",
        colour_name="Black",
        slot_kind=SlotKind.FEEDER,
        channel=1,
        estimate_g=Decimal("21.54"),
    )
    stretch = PrintStretch(hour(10), hour(10), hour(11))
    unknown = [interval(BLACK_C, 8, 12), interval(BLACK_A, 12, None, given=SlotStart.UNKNOWN)]
    definite = [interval(BLACK_C, 8, 12), interval(BLACK_A, 12, None)]

    split = certain_spools(use, stretch, unknown, stock)
    assert split.unanswered_swaps == (BLACK_C, BLACK_A)
    assert [spool.estimate_g for spool in split.spools] == [None, None]

    answered = certain_spools(use, stretch, unknown, stock, answered={BLACK_A, BLACK_C})
    assert answered.unanswered_swaps == ()
    assert [spool.spool_id for spool in answered.spools] == [BLACK_C, BLACK_A]

    [only] = certain_spools(use, stretch, definite, stock).spools
    assert (only.spool_id, only.estimate_g) == (BLACK_C, Decimal("21.54"))


@pytest.mark.parametrize("started", [None, 10], ids=["unknown print start", "known print start"])
def test_a_logged_print_considers_a_swap_saved_after_its_end(started: int | None) -> None:
    start = None if started is None else hour(started)
    end = hour(11)
    stretch = PrintStretch(start or end, start, end)
    a = interval(BLACK_A, 8, 12)
    told = KnownContent(SlotKind.FEEDER, 1, BLACK_A, hour(8))
    uses = (
        PrintUse(
            material="PETG",
            colour_name="Black",
            estimate_g=Decimal("21.54"),
            chosen_spool_id=BLACK_A,
            known_when_named=(told,),
        ),
    )
    stock = [
        Spool(id=spool_id, material="PETG", colour_name="Black") for spool_id in (BLACK_A, BLACK_C)
    ]

    unknown = interval(BLACK_C, 12, None, given=SlotStart.UNKNOWN)
    found = spools_of_logged(uses, stretch, (a, unknown), stock, answered=lambda _: {BLACK_A})
    assert [spool.spool_id for _, of_use in found for spool in of_use.spools] == [BLACK_A, BLACK_C]
    assert [spool_id for _, of_use in found for spool_id in of_use.unanswered_swaps] == [BLACK_C]
    assert [spool.estimate_g for _, of_use in found for spool in of_use.spools] == [None, None]

    known = interval(BLACK_C, 12, None)
    found = spools_of_logged(uses, stretch, (a, known), stock)
    [only] = [spool for _, of_use in found for spool in of_use.spools]
    assert (only.spool_id, only.estimate_g) == (BLACK_A, Decimal("21.54"))


def test_booking_again_uses_the_logged_spool_before_the_next_printer_report() -> None:
    attempt_id = UUID(int=4)
    told = KnownContent(SlotKind.FEEDER, 1, BLACK_A, hour(8))
    # The printer's first report after putting the print back still has no named spool.
    attempt = AttemptUsage(
        attempt_id=attempt_id,
        printer_id=PRINTER,
        is_voided=False,
        is_removed=False,
        settlement_number=2,
        simulated=False,
        started_at=hour(10),
        effective_at=hour(11),
        uses=stored_uses((PrintUse(known_when_named=(told,)),)),
    )
    restored = SettlementLine(
        id=UUID(int=5), attempt_id=attempt_id, spool_id=BLACK_A, grams=Decimal(9)
    )
    rows = PrintRows(
        attempts={attempt_id: attempt},
        lines={attempt_id: [restored]},
        entries={},
        ended_before=set(),
        settlements={},
        not_before={},
        slots={
            PRINTER: [
                interval(BLACK_A, 8, 12),
                interval(BLACK_C, 12, None, given=SlotStart.UNKNOWN),
            ],
        },
        stock=[Spool(id=spool_id, simulated=False) for spool_id in (BLACK_A, BLACK_C)],
    )

    found = rows.filaments_of(attempt)

    assert [spool.spool_id for _, of_use in found for spool in of_use.spools] == [BLACK_A, BLACK_C]
    assert [spool_id for _, of_use in found for spool_id in of_use.unanswered_swaps] == [BLACK_C]
