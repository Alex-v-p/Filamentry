"""What the result form of a print asks: its spools, and what the weighings say about it."""

from collections.abc import Mapping, Sequence
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.spools.attempts import active_lines
from filamentry.spools.contracts import UsageLine
from filamentry.spools.free_filament_order import Order
from filamentry.spools.free_filament_types import PrintOnSpool
from filamentry.spools.measuring import compare, counted_readings, order_against, used_until
from filamentry.spools.models import AttemptUsage
from filamentry.spools.print_contracts import (
    Measured,
    NotMeasured,
    NotMeasuredReason,
    PrintSpool,
)
from filamentry.spools.print_facts import last_seen_running, open_uses
from filamentry.spools.print_rows import load_prints, merged_records, stretch_of, uses_of
from filamentry.spools.print_spools import certain_spools
from filamentry.spools.unanswered import unanswered_uses


def spools_of_print(
    session: Session, attempt_id: UUID, answers: Sequence[UsageLine] = ()
) -> tuple[PrintSpool, ...]:
    """Per filament, the spools that were in its slot during the print, in the order they joined.

    A line without a spool follows them when nobody knows what was in the slot for a part of the
    print, unless one of the ``answers`` is about it. Empty for a print that was never reported.
    """
    rows = load_prints(session, [AttemptUsage.attempt_id == attempt_id])
    attempt = rows.attempts.get(attempt_id)

    if attempt is None or attempt.uses is None:
        return ()

    slots, stock = rows.slots_of(attempt), rows.stock_for(attempt)
    uses = [
        (use, certain_spools(use, stretch_of(attempt), slots, stock)) for use in uses_of(attempt)
    ]
    unanswered = unanswered_uses(uses, answers)
    found: list[PrintSpool] = []

    for place, (use, of_use) in enumerate(uses):
        found += [
            PrintSpool(
                spool_id=spool.spool_id,
                slot_kind=use.slot_kind,
                channel=use.channel,
                in_slot_from=spool.in_slot_from,
                in_slot_until=spool.in_slot_until,
                estimate_g=spool.estimate_g,
                waste_missing=use.waste_missing and spool.estimate_g is not None,
            )
            for spool in of_use.spools
        ]

        if place in unanswered:
            found.append(PrintSpool(None, use.slot_kind, use.channel, None, None))

    return tuple(found)


def measured_by_weighing(
    session: Session, attempt_id: UUID
) -> Mapping[UUID, Measured | NotMeasured]:
    """Per spool of the print, what the first weighing after its end says that it used.

    Whether the print is confirmed already makes no difference.
    """
    return {
        spool_id: _measured(session, spool_id, on_spool)
        for spool_id, on_spool in _on_each_spool(session, attempt_id).items()
    }


def _measured(session: Session, spool_id: UUID, on_spool: PrintOnSpool) -> Measured | NotMeasured:
    readings = counted_readings(session, spool_id)
    after = next(
        (one for one in readings if order_against(on_spool, one) is Order.BEFORE_ANCHOR), None
    )

    if after is None:
        return NotMeasured(NotMeasuredReason.NOT_WEIGHED)

    return compare(session, readings, after, on_spool.print_id)


def used_before_weighing(session: Session, attempt_id: UUID, spool_id: UUID) -> Decimal | None:
    """ "It had used 4 g by then": what the last weighing during the print showed.

    None when nobody can tell: the amount before wasn't reliable, or another unconfirmed print used
    the spool too.
    """
    on_spool = _on_each_spool(session, attempt_id).get(spool_id)

    if on_spool is None:
        return None

    readings = counted_readings(session, spool_id)
    during = [one for one in readings if order_against(on_spool, one) is Order.AROUND_ANCHOR]

    if not during:
        return None

    used_g = used_until(session, readings, during[-1], attempt_id)

    if isinstance(used_g, NotMeasuredReason) or used_g < 0:
        return None

    return used_g


def _on_each_spool(session: Session, attempt_id: UUID) -> dict[UUID, PrintOnSpool]:
    """The print on every spool that it surely used, by its times only."""
    rows = load_prints(session, [AttemptUsage.attempt_id == attempt_id])
    attempt = rows.attempts.get(attempt_id)

    if attempt is None:
        return {}

    stretch = stretch_of(attempt)
    began = {
        line.spool_id: line.began_at
        for line in active_lines(session, attempt_id)
        if line.spool_id is not None
    }
    began |= {
        use.spool.spool_id: use.spool.began_at
        for use in open_uses(rows, attempt)
        if use.spool.is_certain
    }

    return {
        spool_id: PrintOnSpool(
            print_id=attempt_id,
            label=attempt.label,
            merged_ids=merged_records(attempt),
            began_at=began_at,
            seen_running_until=last_seen_running(attempt),
            ended_by=stretch.ended_by,
        )
        for spool_id, began_at in began.items()
    }
