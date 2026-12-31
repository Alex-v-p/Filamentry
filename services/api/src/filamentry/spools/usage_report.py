"""Reading back confirmed usage: what a print used, what was corrected and what it cost."""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated
from uuid import UUID

from pydantic import PlainSerializer, WithJsonSchema
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload

from filamentry.core.errors import NotFoundError
from filamentry.core.signals import Provenance
from filamentry.spools.administration import LastPrintCost
from filamentry.spools.contracts import AttemptCost, AttemptUsageReport, SettledUsageLine
from filamentry.spools.models import AttemptUsage, SettlementLine, SettlementRow, Spool
from filamentry.spools.settlement_result import is_complete

_CENT = Decimal("0.01")

# Fine enough for the smallest cost there can be: 1 cent for 10 kg, 0.01 g of it.
_FINEST = Decimal("0.00000001")


def filament_cost(
    price: Decimal | None, bought_net_g: Decimal | None, grams: Decimal | None
) -> Decimal | None:
    """What so many grams of a spool cost, unrounded. The one place that knows the formula.

    ``price`` is for ``bought_net_g`` grams. None: one of the three is unknown.
    """
    if price is None or grams is None or not bought_net_g:
        return None

    return price * grams / bought_net_g


def in_cents(cost: Decimal) -> Decimal:
    return cost.quantize(_CENT, ROUND_HALF_UP)


def cost_text(cost: Decimal) -> str:
    """For an answer: at least two decimals, and more where the amount has them."""
    whole, fraction = format(cost.quantize(_FINEST, ROUND_HALF_UP), "f").split(".")

    return f"{whole}.{fraction.rstrip('0').ljust(2, '0')}"


# An amount of money in an answer. The page rounds it when it shows it.
ExactCost = Annotated[
    Decimal,
    PlainSerializer(cost_text, return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "format": "decimal", "examples": ["0.279273"]}),
]


def attempt_costs(
    session: Session, attempt_ids: Sequence[UUID], *, exact: bool = False
) -> dict[UUID, AttemptCost]:
    """Filament cost per settled attempt. Attempts without confirmed usage are left out.

    Uses the price a spool has now, so correcting a price also corrects older prints. ``exact``:
    unrounded, for an answer that the page rounds itself; otherwise in whole cents.
    """
    lines_by_attempt: dict[UUID, list[SettlementLine]] = defaultdict(list)

    for line in session.scalars(
        select(SettlementLine).where(
            SettlementLine.attempt_id.in_(attempt_ids), SettlementLine.superseded_by_id.is_(None)
        )
    ):
        lines_by_attempt[line.attempt_id].append(line)

    spool_ids = {line.spool_id for lines in lines_by_attempt.values() for line in lines}
    spools = {
        spool.id: spool
        for spool in session.scalars(
            select(Spool)
            .where(Spool.id.in_(spool_ids - {None}))
            .execution_options(populate_existing=True)
        )
    }

    return {
        attempt_id: _cost(lines, spools, exact=exact)
        for attempt_id, lines in lines_by_attempt.items()
    }


def _cost(
    lines: Iterable[SettlementLine], spools: dict[UUID, Spool], *, exact: bool
) -> AttemptCost:
    costs = [_line_cost(line, spools) for line in lines]
    known = [cost for cost, _ in costs if cost is not None]

    is_complete = all(cost is not None and not is_minimum for cost, is_minimum in costs)

    total = sum(known, Decimal(0)) if known else None

    # Rounded once, at the end, so the parts of a print add up.
    if total is not None and not exact:
        total = in_cents(total)

    return AttemptCost(
        known_cost=total,
        complete=is_complete,
        is_minimum=bool(known) and not is_complete,
    )


def _known_grams(line: SettlementLine | SettledUsageLine) -> tuple[Decimal | None, bool]:
    """What this line used, and whether that is "at least" so much.

    Of a spool that was weighed during the print sometimes only the part after it is known. 0 g
    after it says nothing about the whole print.
    """
    if line.grams is not None:
        return line.grams, False

    return line.after_weigh_in_g or None, True


@dataclass(frozen=True)
class LineUse:
    """One booked line: what is known of its grams and cost.

    ``is_minimum``: both are only a part, the rest of this line is unknown.
    """

    grams: Decimal | None
    cost: Decimal | None
    is_minimum: bool


def line_use(
    line: SettlementLine | SettledUsageLine, price: Decimal | None, bought_net_g: Decimal | None
) -> LineUse:
    """``price`` and ``bought_net_g`` are of the line's spool, None without a spool."""
    grams, is_part = _known_grams(line)

    # 0 g on an unknown spool: there was no other spool, so it cost nothing.
    if line.spool_id is None and grams == 0:
        cost: Decimal | None = Decimal(0)
    else:
        cost = filament_cost(price, bought_net_g, grams)

    return LineUse(grams=grams, cost=cost, is_minimum=is_part and grams is not None)


def _line_cost(line: SettlementLine, spools: dict[UUID, Spool]) -> tuple[Decimal | None, bool]:
    """For a total: the cost, and whether the total is "at least" because of this line."""
    spool = None if line.spool_id is None else spools[line.spool_id]
    used = line_use(
        line,
        None if spool is None else spool.price,
        None if spool is None else spool.bought_net_g,
    )

    return used.cost, used.cost is None or used.is_minimum


def last_print_cost(session: Session, spool_id: UUID) -> LastPrintCost | None:
    """What the last confirmed print with known grams from this spool cost. None: no such print."""
    line = session.scalars(
        select(SettlementLine)
        .join(AttemptUsage, AttemptUsage.attempt_id == SettlementLine.attempt_id)
        .where(
            SettlementLine.spool_id == spool_id,
            SettlementLine.superseded_by_id.is_(None),
            or_(SettlementLine.grams.is_not(None), SettlementLine.after_weigh_in_g > 0),
        )
        .order_by(AttemptUsage.effective_at.desc(), SettlementLine.id.desc())
        .limit(1)
    ).one_or_none()

    if line is None:
        return None

    # Two colours of one print can come from the same spool.
    of_print = session.scalars(
        select(SettlementLine).where(
            SettlementLine.attempt_id == line.attempt_id,
            SettlementLine.spool_id == spool_id,
            SettlementLine.superseded_by_id.is_(None),
        )
    ).all()
    total_g, is_minimum = _total(of_print)
    assert total_g is not None  # noqa: S101 - it was looked up by its grams
    cost = _cost(of_print, {spool_id: session.get_one(Spool, spool_id)}, exact=True)

    return LastPrintCost(
        attempt_id=line.attempt_id,
        label=session.get_one(AttemptUsage, line.attempt_id).label,
        grams=total_g,
        cost=cost.known_cost,
        is_minimum=is_minimum,
    )


def _total(lines: Iterable[SettlementLine]) -> tuple[Decimal | None, bool]:
    """What is known, added up. None: nothing is."""
    found = [_known_grams(line) for line in lines]
    known = [grams for grams, _ in found if grams is not None]
    total_g = sum(known, Decimal(0)) if known else None

    return total_g, total_g is not None and any(is_minimum for _, is_minimum in found)


def attempt_usage(session: Session, attempt_id: UUID) -> AttemptUsageReport:
    """The confirmed usage of an attempt, with every line that a correction replaced."""
    attempt = session.get(AttemptUsage, attempt_id)

    if attempt is None or not attempt.is_settled:
        raise NotFoundError("No usage is confirmed for this print.", code="usage_not_confirmed")

    numbers = {
        row.id: row.number
        for row in session.scalars(
            select(SettlementRow).where(SettlementRow.attempt_id == attempt_id)
        )
    }
    rows = session.scalars(
        select(SettlementLine)
        .options(joinedload(SettlementLine.booking, innerjoin=True))
        .where(SettlementLine.attempt_id == attempt_id)
        .order_by(SettlementLine.channel, SettlementLine.id)
    ).all()
    current = [row for row in rows if row.superseded_by_id is None]
    replaced = [row for row in rows if row.superseded_by_id is not None]
    total_g, is_minimum = _total(current)

    return AttemptUsageReport(
        attempt_id=attempt_id,
        planned_run_id=attempt.planned_run_id,
        settlement_number=attempt.settlement_number,
        simulated=attempt.simulated,
        complete=is_complete(session, attempt_id),
        lines=tuple(_described(row, numbers) for row in current),
        history=tuple(_described(row, numbers) for row in replaced),
        cost=attempt_costs(session, [attempt_id])[attempt_id],
        total_g=total_g,
        total_is_minimum=is_minimum,
    )


def _described(line: SettlementLine, numbers: dict[UUID, int]) -> SettledUsageLine:
    superseded_by_id = line.superseded_by_id

    return SettledUsageLine(
        line_id=line.line_id,
        settlement_number=numbers[line.settlement_id],
        recorded_at=line.created_at,
        superseded_by=None if superseded_by_id is None else numbers[superseded_by_id],
        spool_id=line.spool_id,
        channel=line.channel,
        grams=line.grams,
        provenance=Provenance(line.provenance),
        after_weigh_in_g=line.after_weigh_in_g,
        part_after_unknown=line.part_after_unknown,
        weigh_in_id=line.weigh_in_id,
        counted_at_log=line.counted_at_log,
        waste_missing=line.waste_missing,
        estimate_g=line.estimate_g,
        estimate_was_current=line.estimate_was_current,
    )
