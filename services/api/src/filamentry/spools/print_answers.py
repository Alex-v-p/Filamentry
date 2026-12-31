"""What the result form of a print asks: its spools, and what the weighings say about it."""

from collections.abc import Mapping, Sequence
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.spools.contracts import SlotKind, UsageLine
from filamentry.spools.free_filament_order import Order
from filamentry.spools.free_filament_types import PrintOnSpool
from filamentry.spools.measuring import compare, counted_readings, order_against, used_until
from filamentry.spools.models import AttemptUsage
from filamentry.spools.open_uses import names_its_spool, open_uses
from filamentry.spools.print_contracts import (
    Measured,
    NotMeasured,
    NotMeasuredReason,
    PrintSpool,
)
from filamentry.spools.print_facts import last_seen_running, spool_for_line, start_of_line
from filamentry.spools.print_rows import (
    later_parts,
    load_prints,
    merged_records,
    stretch_of,
    uses_of,
)


def spools_of_print(
    session: Session, attempt_id: UUID, *, answers: Sequence[UsageLine] | None = None
) -> tuple[PrintSpool, ...]:
    """Per filament, the spools that were in its slot during the print, in the order they joined.

    A line without a spool follows them when nobody knows what was in the slot for a part of the
    print. Empty for a print that was never reported.
    """
    rows = load_prints(session, [AttemptUsage.attempt_id == attempt_id])
    attempt = rows.attempts.get(attempt_id)

    if attempt is None or attempt.uses is None:
        return ()

    found: list[PrintSpool] = []

    for use, of_use in rows.filaments_of(attempt, answers=answers):
        found += [
            PrintSpool(
                spool_id=spool.spool_id,
                slot_kind=use.slot_kind,
                channel=use.channel,
                in_slot_from=spool.in_slot_from,
                in_slot_until=spool.in_slot_until,
                estimate_g=spool.estimate_g,
                waste_missing=use.waste_missing and spool.estimate_g is not None,
                from_uncertain_swap=spool.spool_id in of_use.uncertain_swaps,
            )
            for spool in of_use.spools
        ]

        if of_use.has_gap and not names_its_spool(attempt, use):
            found.append(PrintSpool(None, use.slot_kind, use.channel, None, None))

    # A report names either slots or plate colours. With a reported holder, a slotless
    # unknown comes from the kept form. It can describe the same gap in the holder.
    # Match it once, leaving the stock evidence and any other colours intact. An inferred
    # holder alongside unnumbered plate colours has no such overlap.
    holder_gap = PrintSpool(None, SlotKind.EXTERNAL, None, None, None)
    unnumbered = PrintSpool(None, None, None, None, None)
    if (
        holder_gap in found
        and unnumbered in found
        and any(use.slot_kind is SlotKind.EXTERNAL for use in uses_of(attempt))
    ):
        found.remove(unnumbered)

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
    filaments = rows.filaments_of(attempt)
    began = {
        line.spool_id: start_of_line(
            line, spool_for_line(line, filaments, rows.settlements.get(attempt_id, []))
        )
        for line in rows.lines.get(attempt_id, [])
        if line.spool_id is not None
    }
    began |= {
        use.spool.spool_id: use.spool.began_at
        for use in open_uses(rows, attempt, for_measurement=True)
        if use.spool.is_certain
    }

    return {
        spool_id: PrintOnSpool(
            print_id=attempt_id,
            label=attempt.label,
            merged_ids=merged_records(attempt),
            later_part_ids=later_parts(attempt),
            began_at=began_at,
            seen_running_until=last_seen_running(attempt),
            ended_by=stretch.ended_by,
        )
        for spool_id, began_at in began.items()
    }
