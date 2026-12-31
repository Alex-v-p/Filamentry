"""What a weighing says about the print before it: the amount before, less the amount after.

That only is what the print used when the amount before was reliable and nothing else can have
taken from the spool in between (D4, "Which question comes with a weighing", row 3).
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.idempotency import fingerprint
from filamentry.spools.administration import UnconfirmedPrint, UsageSuggestion, WeighedWhen
from filamentry.spools.attempts import active_lines
from filamentry.spools.books import counts, in_order, load_books, to_anchor
from filamentry.spools.free_filament import what_is_free
from filamentry.spools.free_filament_order import Order, comes_after, judge
from filamentry.spools.free_filament_types import (
    AmountCertainty,
    Anchor,
    AnchorKind,
    Change,
    PrintOnSpool,
    SpoolFacts,
)
from filamentry.spools.models import AttemptUsage, LedgerEntry, SettlementLine, WeighIn
from filamentry.spools.print_contracts import Measured, MeasuredUse, NotMeasured, NotMeasuredReason
from filamentry.spools.print_facts import (
    CONFIRMED_AMOUNTS,
    SpoolReadings,
    entry_stretch,
    with_answers,
)
from filamentry.spools.print_rows import later_parts, merged_records
from filamentry.spools.print_spools import SpoolInPrint


def weighing_id_at(session: Session, spool_id: UUID, measured_at: datetime) -> UUID | None:
    """Resolve a legacy timestamp only if it identifies one reading, including undone ones."""
    ids = session.scalars(
        select(WeighIn.id)
        .where(WeighIn.spool_id == spool_id, WeighIn.measured_at == measured_at)
        .limit(2)
    ).all()
    return ids[0] if len(ids) == 1 else None


def weighing_outside_print(
    session: Session, weighing_id: UUID, started_at: datetime | None, ended_at: datetime | None
) -> bool:
    """A corrected time can put an inherited split outside the print.

    Not when another weighing that counts lies during it: then the split stays unknown, instead of
    a new question that keeps the owner from saving the times.
    """

    def is_outside(reading: WeighIn) -> bool:
        return (started_at is not None and started_at >= reading.place_at) or (
            ended_at is not None and ended_at <= reading.place_at
        )

    def may_be_during(reading: WeighIn) -> bool:
        # "After it started" also counts for a weighing from before the start that was given.
        return reading.relation == WeighedWhen.AFTER_START or not is_outside(reading)

    reading = session.get(WeighIn, weighing_id)
    if reading is None or not is_outside(reading):
        return False

    return not any(
        may_be_during(other)
        for other in counted_readings(session, reading.spool_id)
        if other.id != reading.id
    )


def counted_readings(session: Session, spool_id: UUID) -> list[WeighIn]:
    """Every weigh-in of the spool that counts, in its place in the history."""
    rows = session.scalars(
        select(WeighIn)
        .where(WeighIn.spool_id == spool_id, counts())
        .execution_options(populate_existing=True)
    )

    return sorted(rows, key=in_order)


def order_against(on_spool: PrintOnSpool, reading: WeighIn) -> Order:
    """The print compared with this weigh-in, as if it were the last one."""
    answered = with_answers(on_spool, SpoolReadings(reading, ()))

    return judge(answered, to_anchor(reading)).order


def change_order(change: Change, reading: WeighIn) -> Order:
    """What was thrown away or added, compared with a weigh-in."""
    anchor = to_anchor(reading)
    is_after = anchor is None or comes_after(change, anchor)

    return Order.AFTER_ANCHOR if is_after else Order.BEFORE_ANCHOR


def entry_order(
    entry: LedgerEntry,
    line: SettlementLine,
    attempt: AttemptUsage,
    reading: WeighIn,
    spool: SpoolInPrint | None = None,
) -> Order:
    """What a print took off, one ledger entry of its line, compared with a weigh-in."""
    stretch = entry_stretch(entry, line, spool)
    part = PrintOnSpool(
        print_id=attempt.attempt_id,
        label=None,
        merged_ids=merged_records(attempt),
        later_part_ids=later_parts(attempt),
        began_at=stretch.began_at,
        seen_running_until=attempt.ended_after,
        ended_by=entry.occurred_at,
        used=(stretch,),
    )
    judged = judge(with_answers(part, SpoolReadings(reading, ())), to_anchor(reading))

    if judged.came_off:
        return Order.AFTER_ANCHOR

    return Order.AROUND_ANCHOR if judged.unsplit else Order.BEFORE_ANCHOR


def used_until(
    session: Session, readings: Sequence[WeighIn], reading: WeighIn, attempt_id: UUID
) -> Decimal | NotMeasuredReason:
    """What this print took between the weigh-in before ``reading`` and this one, or why not.

    ``readings``: all that count, in order. The result can be 0 or below: the spool didn't get
    lighter.
    """
    since = [one.id for one in readings if in_order(one) >= in_order(reading)]
    book = load_books(session, [reading.spool_id], without_readings=since, for_measurement=True)[
        reading.spool_id
    ]
    anchor = book.facts.anchor

    if anchor is None:
        return NotMeasuredReason.UNKNOWN

    others = [
        on_spool
        for on_spool in book.facts.prints
        if on_spool.print_id != attempt_id and not _began_after(on_spool, reading)
    ]
    own = [
        replace(on_spool, used=None)
        for on_spool in book.facts.prints
        if on_spool.print_id == attempt_id
    ]
    before = SpoolFacts(
        anchor=anchor,
        changes=tuple(
            change
            for change in book.facts.changes
            if change_order(change, reading) is Order.BEFORE_ANCHOR
        ),
        prints=(*others, *own),
    )
    free = what_is_free(before, now=reading.measured_at)
    unreliable = _why_unreliable(free.certainty, anchor, reading, free.estimated_since_g)

    if unreliable is not None:
        return unreliable

    if any(_may_have_taken(on_spool, anchor, reading) for on_spool in others):
        return NotMeasuredReason.OTHER_PRINT

    assert free.net_g is not None  # noqa: S101 - there is an anchor
    assert reading.net_g is not None  # noqa: S101 - it counts

    return free.net_g - reading.net_g


def compare(
    session: Session, readings: Sequence[WeighIn], reading: WeighIn, attempt_id: UUID
) -> Measured | NotMeasured:
    used_g = used_until(session, readings, reading, attempt_id)

    if isinstance(used_g, NotMeasuredReason):
        return NotMeasured(used_g)

    return Measured(used_g) if used_g > 0 else NotMeasured(NotMeasuredReason.NOT_LIGHTER)


def _began_after(on_spool: PrintOnSpool, reading: WeighIn) -> bool:
    """Also by what the owner said about this print with this weigh-in."""
    began_at = with_answers(on_spool, SpoolReadings(reading, ())).began_at

    return began_at is not None and began_at >= reading.place_at


def _why_unreliable(
    certainty: AmountCertainty, anchor: Anchor, reading: WeighIn, estimated_g: Decimal
) -> NotMeasuredReason | None:
    if certainty is AmountCertainty.AT_MOST:
        return NotMeasuredReason.AT_MOST
    if anchor.kind is AnchorKind.ROUGH or reading.is_rough:
        return NotMeasuredReason.ROUGH

    return NotMeasuredReason.ESTIMATED if estimated_g > 0 else None


def _may_have_taken(on_spool: PrintOnSpool, anchor: Anchor, reading: WeighIn) -> bool:
    """Whether another print took an unknown amount between the two weigh-ins."""
    judged = judge(on_spool, anchor)

    if judged.is_unconfirmed or judged.grams_unknown:
        return judged.order is not Order.BEFORE_ANCHOR

    # Its grams are known, but nobody knows how many of them this weigh-in already saw.
    return order_against(on_spool, reading) is Order.AROUND_ANCHOR


def suggest_usage(session: Session, reading: WeighIn) -> UsageSuggestion | None:
    """The difference that this weigh-in shows, when it can only be the one print that waits.

    Not for a print whose result is unknown, or that may be the same as another one: those are
    never confirmed from a weighing.
    """
    readings = counted_readings(session, reading.spool_id)
    since = [one.id for one in readings if in_order(one) >= in_order(reading)]
    book = load_books(session, [reading.spool_id], without_readings=since, for_measurement=True)[
        reading.spool_id
    ]
    waiting = [
        on_spool
        for on_spool in book.facts.prints
        if (judged := judge(on_spool, book.facts.anchor)).order is not Order.BEFORE_ANCHOR
        and (judged.is_unconfirmed or judged.grams_unknown)
        and not _began_after(on_spool, reading)
    ]

    if len(waiting) != 1:
        return None

    [on_spool] = waiting
    attempt = session.get(AttemptUsage, on_spool.print_id)
    is_over = order_against(on_spool, reading) is Order.BEFORE_ANCHOR

    if attempt is None or attempt.result is None or attempt.same_print_open:
        return None

    if not (on_spool.is_certain and is_over):
        return None

    measured = compare(session, readings, reading, on_spool.print_id)

    if isinstance(measured, NotMeasured):
        return None

    return UsageSuggestion(
        used_g=measured.used_g,
        prints=(
            UnconfirmedPrint(
                planned_run_id=attempt.planned_run_id,
                attempt_id=attempt.attempt_id,
                channel=None,
                label=attempt.label,
            ),
        ),
    )


def measured_use(session: Session, weigh_in_id: UUID) -> MeasuredUse | None:
    """Read an offer again, even after newer readings. No quality or piece evidence is required.

    Only a complete interval between reliable weighings can measure the whole print. A scale
    cannot divide a combined amount between two open lines or two possible prints.
    """
    reading = session.get(WeighIn, weigh_in_id, populate_existing=True)
    if reading is None or reading.why_not_counted is not None or reading.is_rough:
        return None

    spool_id = reading.spool_id
    readings = counted_readings(session, spool_id)
    since = [one.id for one in readings if in_order(one) >= in_order(reading)]
    book = load_books(session, [spool_id], without_readings=since, for_measurement=True)[spool_id]
    previous = book.reading
    if previous is None or previous.is_rough or previous.place_at >= reading.place_at:
        return None

    candidates = []
    for on_spool in book.facts.prints:
        judged = judge(on_spool, book.facts.anchor)
        if judged.order is Order.BEFORE_ANCHOR or _began_after(on_spool, reading):
            continue
        if judged.is_settled and not any(part.is_estimate for part in judged.came_off):
            continue

        if (
            not on_spool.is_certain
            or judged.order is not Order.AFTER_ANCHOR
            or order_against(on_spool, reading) is not Order.BEFORE_ANCHOR
        ):
            return None

        candidates.append(on_spool)

    if len(candidates) != 1:
        return None

    [candidate] = candidates
    attempt_id = candidate.print_id
    attempt = session.get(AttemptUsage, attempt_id)
    if attempt is None or attempt.is_removed or attempt.same_print_open:
        return None

    measured = compare(session, readings, reading, attempt_id)
    if isinstance(measured, NotMeasured):
        return None

    lines = active_lines(session, attempt_id)
    here = [line for line in lines if line.spool_id == spool_id]
    pending = [
        line for line in here if line.grams is None or line.provenance not in CONFIRMED_AMOUNTS
    ]
    if (lines and not here) or (here and len(pending) != 1):
        return None

    line = pending[0] if pending else None
    others = [one.grams for one in here if one is not line and one.grams is not None]
    rest = measured.used_g - sum(others, Decimal(0))
    if rest < 0 or (line is not None and line.after_weigh_in_g is not None):
        return None

    basis = fingerprint(
        {
            "spool": spool_id,
            "revision": book.spool.stock_revision,
            "attempt": attempt_id,
            "number": attempt.settlement_number,
            "start": candidate.began_at,
            "end": candidate.ended_by,
            "anchors": [
                (one.id, one.tare_id, one.place_at, one.net_g) for one in (previous, reading)
            ],
            "used": rest,
        }
    )
    return MeasuredUse(
        weigh_in_id,
        attempt_id,
        spool_id,
        rest,
        basis,
        line.line_id if line else None,
        line.channel if line else None,
    )
