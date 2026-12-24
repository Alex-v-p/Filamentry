"""Reading back confirmed usage: what a print used, what was corrected and what it cost."""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.errors import NotFoundError
from filamentry.core.signals import Provenance
from filamentry.spools.administration import LastPrintCost
from filamentry.spools.attempts import is_complete
from filamentry.spools.contracts import AttemptCost, AttemptUsageReport, SettledUsageLine
from filamentry.spools.models import AttemptUsage, SettlementLine, SettlementRow, Spool

_CENT = Decimal("0.01")


def attempt_costs(session: Session, attempt_ids: Sequence[UUID]) -> dict[UUID, AttemptCost]:
    """Filament cost per settled attempt. Attempts without confirmed usage are left out.

    Uses the price a spool has now, so correcting a price also corrects older prints.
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

    return {attempt_id: _cost(lines, spools) for attempt_id, lines in lines_by_attempt.items()}


def _cost(lines: Iterable[SettlementLine], spools: dict[UUID, Spool]) -> AttemptCost:
    costs = [_line_cost(line, spools) for line in lines]
    known = [cost for cost in costs if cost is not None]

    # Rounded once, at the end, so the parts of a print add up.
    return AttemptCost(
        known_cost=sum(known, Decimal(0)).quantize(_CENT, ROUND_HALF_UP) if known else None,
        complete=len(known) == len(costs),
    )


def _line_cost(line: SettlementLine, spools: dict[UUID, Spool]) -> Decimal | None:
    if line.spool_id is None or line.grams is None:
        return None

    spool = spools[line.spool_id]

    if spool.price is None or spool.bought_net_g is None:
        return None

    return spool.price * line.grams / spool.bought_net_g


def last_print_cost(session: Session, spool_id: UUID) -> LastPrintCost | None:
    """What the last confirmed print with known grams from this spool cost. None: no such print."""
    raise NotImplementedError


def attempt_usage(session: Session, attempt_id: UUID) -> AttemptUsageReport:
    """The confirmed usage of an attempt, with every line that a correction replaced."""
    attempt = session.get(AttemptUsage, attempt_id)

    if attempt is None or attempt.settlement_number == 0:
        raise NotFoundError("No usage is confirmed for this print.", code="usage_not_confirmed")

    numbers = {
        row.id: row.number
        for row in session.scalars(
            select(SettlementRow).where(SettlementRow.attempt_id == attempt_id)
        )
    }
    rows = session.scalars(
        select(SettlementLine)
        .where(SettlementLine.attempt_id == attempt_id)
        .order_by(SettlementLine.channel, SettlementLine.id)
    ).all()
    current = [row for row in rows if row.superseded_by_id is None]
    replaced = [row for row in rows if row.superseded_by_id is not None]

    return AttemptUsageReport(
        attempt_id=attempt_id,
        planned_run_id=attempt.planned_run_id,
        settlement_number=attempt.settlement_number,
        simulated=attempt.simulated,
        complete=is_complete(current),
        lines=tuple(_described(row, numbers) for row in current),
        history=tuple(_described(row, numbers) for row in replaced),
        cost=attempt_costs(session, [attempt_id])[attempt_id],
    )


def _described(line: SettlementLine, numbers: dict[UUID, int]) -> SettledUsageLine:
    superseded_by_id = line.superseded_by_id

    return SettledUsageLine(
        settlement_number=numbers[line.settlement_id],
        recorded_at=line.created_at,
        superseded_by=None if superseded_by_id is None else numbers[superseded_by_id],
        spool_id=line.spool_id,
        channel=line.channel,
        grams=line.grams,
        provenance=Provenance(line.provenance),
    )
