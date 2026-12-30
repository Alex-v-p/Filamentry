"""Read legacy booking rows with the same balances as 0c8fa100."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest

from filamentry.core.signals import Provenance
from filamentry.spools.contracts import SlotKind, SlotStart
from filamentry.spools.free_filament import what_is_free
from filamentry.spools.free_filament_types import Anchor, SpoolFacts
from filamentry.spools.margin import SpareWanted
from filamentry.spools.models import AttemptUsage, LedgerEntry, SettlementLine, SlotInterval, Spool
from filamentry.spools.print_contracts import PrintUse
from filamentry.spools.print_facts import SpoolReadings, prints_on_spool
from filamentry.spools.print_rows import PrintRows, stored_uses


def at(minute: int) -> datetime:
    return datetime(2026, 1, 15, 10, minute, tzinfo=UTC)


@pytest.mark.parametrize("edits", [(30,), (30, 5), (30, 40, 5), (30, 5, 30, 5)])
@pytest.mark.parametrize("unknown_departure", [False, True])
@pytest.mark.parametrize(
    ("grams", "part", "net", "available", "upper_bound"),
    [
        (9, None, 167, 167, False),
        (0, None, 176, 176, False),
        (None, None, 176, 0, True),
        (9, 5, 171, 171, False),
    ],
)
def test_booked_day(
    edits: tuple[int, ...],
    grams: int | None,
    part: int | None,
    net: int,
    available: int,
    *,
    upper_bound: bool,
    unknown_departure: bool,
) -> None:
    printer, print_id, black_a, black_c, line_id = (UUID(int=i) for i in range(1, 6))
    attempt = AttemptUsage(
        attempt_id=print_id,
        printer_id=printer,
        is_voided=False,
        is_removed=False,
        settlement_number=1,
        simulated=False,
        started_at=at(0),
        effective_at=at(59),
        ended_after=at(59),
        merged_ids=[],
        later_part_ids=[],
        uses=stored_uses((PrintUse(slot_kind=SlotKind.FEEDER, channel=1),)),
    )
    start = at(30 if part is None else 5)
    line = SettlementLine(
        id=line_id,
        attempt_id=print_id,
        spool_id=black_c,
        channel=1,
        grams=None if grams is None else Decimal(grams),
        began_at=start,
        split_at=None if part is None else at(15),
        after_weigh_in_g=None if part is None else Decimal(part),
    )
    entries: list[LedgerEntry] = []
    if grams:
        parts = (
            [(grams, start, at(59))]
            if part is None
            else [(grams - part, start, at(15)), (part, at(15), at(59))]
        )
        entries = [
            LedgerEntry(
                grams=Decimal(-amount),
                began_at=began,
                occurred_at=end,
                provenance=Provenance.MANUAL,
            )
            for amount, began, end in parts
        ]

    for minute in edits:
        slots = [
            SlotInterval(
                printer_id=printer,
                slot_kind=SlotKind.FEEDER,
                channel=1,
                spool_id=spool,
                loaded_from=since,
                loaded_until=until,
                start_given=SlotStart.ENTERED,
            )
            for spool, since, until in [(black_a, at(0), at(minute)), (black_c, at(minute), None)]
        ]
        stock = [Spool(id=spool, simulated=False) for spool in (black_a, black_c)]
        if unknown_departure:
            # Old rows carry no provisional-start facts. D's missing time puts both
            # spools in question, but cannot move C's booked start across the scale.
            black_d = UUID(int=6)
            noon = at(0).replace(hour=12)
            slots[-1].loaded_until = noon
            slots.append(
                SlotInterval(
                    printer_id=printer,
                    slot_kind=SlotKind.FEEDER,
                    channel=1,
                    spool_id=black_d,
                    loaded_from=noon,
                    start_given=SlotStart.UNKNOWN,
                )
            )
            stock.append(Spool(id=black_d, simulated=False))

        rows = PrintRows(
            attempts={print_id: attempt},
            lines={print_id: [line]},
            entries={line_id: entries},
            ended_before=set(),
            settlements={},
            not_before={},
            slots={printer: slots},
            stock=stock,
        )
        prints = prints_on_spool(rows, black_c, {}, SpoolReadings(None, ()), [], SpareWanted())
        facts = SpoolFacts(Anchor(Decimal(176), at(15), at(15)), prints=prints)
        free = what_is_free(facts, now=at(59))
        assert (free.net_g, free.new_plates_g, free.is_upper_bound) == (
            Decimal(net),
            Decimal(available),
            upper_bound,
        )
