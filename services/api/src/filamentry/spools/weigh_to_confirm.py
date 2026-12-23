"""What a new reading says about prints whose usage is not confirmed yet."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.spools.administration import UnconfirmedPrint, UsageSuggestion
from filamentry.spools.balance import ZERO, Balance, is_contained
from filamentry.spools.contracts import AmountState, ReservationState
from filamentry.spools.models import AttemptUsage, SettlementLine, WeighIn
from filamentry.spools.stock import SpoolBook


@dataclass(frozen=True)
class _UnconfirmedUse:
    """One channel of a print that ended, or may have ended, without a confirmed amount."""

    print_key: UUID  # the planned run, or the attempt when it was not planned
    planned_run_id: UUID | None
    attempt_id: UUID | None
    channel: int | None
    label: str | None
    started_at: datetime | None
    ended_by: datetime | None


def suggest_usage(
    session: Session, before: SpoolBook, reading: WeighIn, after: Balance
) -> UsageSuggestion | None:
    """The measured difference, when it can only come from prints that wait for confirmation.

    Both ends must be weighed, and every waiting print must lie entirely between the two readings:
    otherwise the difference is not the usage of a print, and nothing is suggested. The same goes
    for a print on this spool that has started and not ended: the scale may show its usage too.
    """
    previous = before.reading
    both_weighed = (
        previous is not None
        and previous.amount_state is AmountState.MEASURED
        and reading.amount_state is AmountState.MEASURED
    )

    if previous is None or not both_weighed:
        return None

    used_g = (before.balance.net_g or ZERO) - (after.net_g or ZERO)
    waiting = [
        use
        for use in _unconfirmed_uses(session, before)
        if use.ended_by is None or not is_contained(use.ended_by, previous)
    ]
    all_in_between = all(
        use.started_at is not None
        and use.started_at >= previous.measured_at
        and use.ended_by is not None
        and is_contained(use.ended_by, reading)
        for use in waiting
    )

    if not waiting or not all_in_between or used_g <= 0:
        return None

    if _has_unfinished_print(session, before):
        return None

    return UsageSuggestion(
        used_g=used_g,
        prints=_group_by_print(waiting),
        includes_estimates=before.balance.estimated_since_g != 0,
    )


def _has_unfinished_print(session: Session, book: SpoolBook) -> bool:
    """A run with an attempt has started; its reservation is held until that attempt ends."""
    held_runs = {hold.planned_run_id for hold in book.holds if hold.state == ReservationState.HELD}
    started = select(AttemptUsage.attempt_id).where(
        AttemptUsage.planned_run_id.in_(held_runs), AttemptUsage.simulated.is_(False)
    )

    return session.scalar(started.limit(1)) is not None


def _unconfirmed_uses(session: Session, book: SpoolBook) -> list[_UnconfirmedUse]:
    """From the reservations that wait for usage, and from settled lines without grams."""
    waiting_holds = [
        hold for hold in book.holds if hold.state == ReservationState.AWAITING_SETTLEMENT
    ]
    run_ids = {hold.planned_run_id for hold in waiting_holds}
    attempt_of_run = {
        attempt.planned_run_id: attempt.attempt_id
        for attempt in session.scalars(
            select(AttemptUsage).where(AttemptUsage.planned_run_id.in_(run_ids))
        )
    }
    uses = [
        _UnconfirmedUse(
            print_key=hold.planned_run_id,
            planned_run_id=hold.planned_run_id,
            attempt_id=attempt_of_run.get(hold.planned_run_id),
            channel=hold.channel,
            label=hold.label,
            started_at=hold.started_at,
            ended_by=hold.ended_by,
        )
        for hold in waiting_holds
    ]

    lines_without_grams = session.execute(
        select(SettlementLine, AttemptUsage)
        .join(AttemptUsage, AttemptUsage.attempt_id == SettlementLine.attempt_id)
        .where(
            SettlementLine.spool_id == book.spool.id,
            SettlementLine.superseded_by_id.is_(None),
            SettlementLine.grams.is_(None),
            AttemptUsage.simulated.is_(False),
        )
        .order_by(SettlementLine.id)
    )

    for line, attempt in lines_without_grams:
        # Its reservation is in the list already.
        if attempt.planned_run_id in run_ids:
            continue

        uses.append(
            _UnconfirmedUse(
                print_key=attempt.attempt_id,
                planned_run_id=attempt.planned_run_id,
                attempt_id=attempt.attempt_id,
                channel=line.channel,
                label=None,
                started_at=attempt.started_at,
                ended_by=attempt.effective_at,
            )
        )

    return uses


def _group_by_print(uses: Sequence[_UnconfirmedUse]) -> tuple[UnconfirmedPrint, ...]:
    by_print: dict[UUID, list[_UnconfirmedUse]] = {}

    for use in uses:
        by_print.setdefault(use.print_key, []).append(use)

    return tuple(
        UnconfirmedPrint(
            planned_run_id=group[0].planned_run_id,
            attempt_id=group[0].attempt_id,
            channel=group[0].channel if len(group) == 1 else None,
            label=group[0].label,
        )
        for group in by_print.values()
    )
