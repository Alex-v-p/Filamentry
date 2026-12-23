"""What happens to a run's reservations once it was printed: wait, close, reopen or restore."""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import APP, ActivityEvent
from filamentry.spools.balance import ACTIVE_STATES
from filamentry.spools.contracts import AttemptTimes, ReservationState
from filamentry.spools.models import ReservationRow, SettlementLine
from filamentry.spools.reservation_rows import lock_runs, rows_of_runs
from filamentry.spools.stock import (
    load_books,
    lock_spools,
    mark_stock_changed,
    refuse_over_allocation,
    refuse_retired,
)


def await_settlement(session: Session, planned_run_id: UUID, times: AttemptTimes) -> None:
    """The run ended in any way: keep its reservation in full until the usage is confirmed.

    A hold whose print certainly ended before the spool's latest weigh-in no longer lowers the
    available grams: the scale has already seen that usage. The hold itself stays. Repeating it
    changes nothing; better times, known after a gap, replace the earlier ones.
    """
    lock_runs(session, [planned_run_id])
    rows = [row for row in rows_of_runs(session, [planned_run_id]) if row.state in ACTIVE_STATES]
    outdated = [
        row
        for row in rows
        if row.state == ReservationState.HELD
        or (row.started_at, row.ended_after, row.ended_by)
        != (times.started_at, times.ended_after, times.ended_by)
    ]

    if not outdated:
        return

    newly_ended = any(row.state == ReservationState.HELD for row in outdated)
    lock_spools(session, {row.spool_id for row in outdated})

    for row in outdated:
        _wait_for_usage(row, times)
    mark_stock_changed(session, {row.spool_id for row in outdated})

    if newly_ended:
        _record_run_event(
            session,
            "reservation.awaiting_usage",
            planned_run_id,
            f"{rows[0].label} ended. Its filament stays reserved until the usage is confirmed.",
        )


@dataclass(frozen=True)
class ConfirmedUsage:
    """What a settlement says about the reservations of its run."""

    attempt_id: UUID
    times: AttemptTimes
    lines: Sequence[SettlementLine]


def spools_of_run(session: Session, planned_run_id: UUID) -> set[UUID]:
    """The spools whose reservation a settlement of this run may change."""
    return {row.spool_id for row in rows_of_runs(session, [planned_run_id])}


def close_reservations(session: Session, planned_run_id: UUID, usage: ConfirmedUsage) -> set[UUID]:
    """Brings the run's reservations in line with the confirmed usage; returns changed spools.

    Requires the locks on the run and its spools. Also used for a correction, which can reopen a
    reservation when an amount turns out to be unknown after all.
    """
    changed: set[UUID] = set()
    reopened: set[UUID] = set()

    for row in rows_of_runs(session, [planned_run_id]):
        belongs_to_run_now = row.state in ACTIVE_STATES
        closed_by_this_attempt = row.closed_by_attempt_id == usage.attempt_id

        if not belongs_to_run_now and not closed_by_this_attempt:
            continue

        target = _state_after(row, usage.lines)

        if row.state == target:
            continue

        if target is ReservationState.AWAITING_SETTLEMENT:
            if not belongs_to_run_now:
                reopened.add(row.spool_id)
            _wait_for_usage(row, usage.times)
        else:
            row.state = target
            row.closed_by_attempt_id = usage.attempt_id
        changed.add(row.spool_id)

    session.flush()
    reopened_books = load_books(session, reopened)

    for book in reopened_books.values():
        refuse_retired(book.spool)
    refuse_over_allocation(reopened_books)

    return changed


def _state_after(row: ReservationRow, lines: Sequence[SettlementLine]) -> ReservationState:
    """Filament that may be gone is never shown as free, so any doubt keeps the reservation."""
    on_channel = [
        line
        for line in lines
        if line.channel is None or row.channel is None or line.channel == row.channel
    ]
    of_spool = [line for line in on_channel if line.spool_id == row.spool_id]

    if any(line.grams is None for line in of_spool):
        return ReservationState.AWAITING_SETTLEMENT
    if any(line.grams for line in of_spool):
        return ReservationState.CONSUMED
    if not of_spool and any(line.spool_id is None for line in on_channel):
        return ReservationState.AWAITING_SETTLEMENT

    return ReservationState.RELEASED


def restore_reservations(session: Session, planned_run_id: UUID, attempt_id: UUID) -> set[UUID]:
    """The attempt was not this run after all, so the run still has to be printed.

    Requires the locks on the run and its spools. Raises ConflictError (``not_enough_filament``)
    when a spool can no longer carry the reservation. A reservation that kept counting while it
    waited promises nothing new, so it never blocks undoing the match.
    """
    books_before = load_books(session, spools_of_run(session, planned_run_id))
    restored: set[UUID] = set()

    for row in rows_of_runs(session, [planned_run_id]):
        is_waiting = row.state == ReservationState.AWAITING_SETTLEMENT

        if is_waiting or row.closed_by_attempt_id == attempt_id:
            row.state = ReservationState.HELD
            row.started_at = None
            row.ended_after = None
            row.ended_by = None
            row.closed_by_attempt_id = None
            restored.add(row.spool_id)

    session.flush()
    more_reserved = {
        spool_id: book
        for spool_id, book in load_books(session, restored).items()
        if book.balance.reserved_g > books_before[spool_id].balance.reserved_g
    }

    for book in more_reserved.values():
        refuse_retired(book.spool)
    refuse_over_allocation(more_reserved)

    return restored


def record_run_closed(session: Session, planned_run_id: UUID) -> None:
    _record_run_event(
        session,
        "reservation.closed",
        planned_run_id,
        "Matched a confirmed print to this planned print and closed its reservation.",
    )


def record_run_restored(session: Session, planned_run_id: UUID) -> None:
    _record_run_event(
        session,
        "reservation.restored",
        planned_run_id,
        "Undid the match with a print and reserved the filament of this planned print again.",
    )


def _record_run_event(session: Session, action: str, planned_run_id: UUID, summary: str) -> None:
    activity.record(
        session,
        ActivityEvent(
            actor=APP,
            action=action,
            target_type="planned_run",
            target_id=planned_run_id,
            summary=summary,
        ),
    )


def _wait_for_usage(row: ReservationRow, times: AttemptTimes) -> None:
    row.state = ReservationState.AWAITING_SETTLEMENT
    row.started_at = times.started_at
    row.ended_after = times.ended_after
    row.ended_by = times.ended_by
    row.closed_by_attempt_id = None
