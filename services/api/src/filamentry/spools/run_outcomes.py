"""What happens to a run's reservations once it was printed: wait, close, reopen or restore."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import APP, ActivityEvent, LinkedItem, Wording
from filamentry.core.clock import utc_now
from filamentry.spools import history_text
from filamentry.spools.balance import ACTIVE_STATES, is_already_weighed
from filamentry.spools.contracts import AttemptTimes, ReservationState
from filamentry.spools.models import ReservationRow, SettlementLine, WeighIn
from filamentry.spools.reservation_rows import held_filament, lock_runs, rows_of_runs
from filamentry.spools.stock import (
    SpoolBook,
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

    Call ``link_run`` as well when the attempt is known: ``unlink_run`` only undoes the wait of a
    run that is linked to its attempt.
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

    newly_ended = [row for row in outdated if row.state == ReservationState.HELD]
    lock_spools(session, {row.spool_id for row in outdated})

    for row in outdated:
        _wait_for_usage(row, times)
    mark_stock_changed(session, {row.spool_id for row in outdated})

    if newly_ended:
        words = history_text.filament_kept(APP, held_filament(session, newly_ended))
        _record_run_event(
            session,
            "reservation.awaiting_usage",
            newly_ended,
            sentence=words.sentence,
            detail=words.detail,
            items=words.items,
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


def open_reservations(session: Session, planned_run_id: UUID) -> list[ReservationRow]:
    """Those that still keep filament. After a settlement: because what it used is unknown."""
    return [row for row in rows_of_runs(session, [planned_run_id]) if row.state in ACTIVE_STATES]


def close_reservations(
    session: Session, planned_run_id: UUID, usage: ConfirmedUsage
) -> list[ReservationRow]:
    """Brings the run's reservations in line with the confirmed usage; returns the changed ones.

    Requires the locks on the run and its spools. Also used for a correction, which can reopen a
    reservation when an amount turns out to be unknown after all.
    """
    changed: list[ReservationRow] = []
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
            # A correction can change how it was closed, not since when.
            row.closed_at = row.closed_at or utc_now()
        changed.append(row)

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


def restore_reservations(
    session: Session, planned_run_id: UUID, attempt_id: UUID
) -> list[ReservationRow]:
    """The attempt was not this run after all, so the run still has to be printed.

    Requires the locks on the run, its attempt and its spools. Raises ConflictError
    (``not_enough_filament``) when the filament was promised to another run in the meantime. When
    the spool is short for any other reason, such as the confirmed usage itself, the reservation
    comes back in full and the stock shows how much is short.
    """
    books_before = load_books(session, spools_of_run(session, planned_run_id))
    freed_at = _freed_at(session, rows_of_runs(session, [planned_run_id]))
    restored: list[ReservationRow] = []

    for row in rows_of_runs(session, [planned_run_id]):
        is_waiting = row.state == ReservationState.AWAITING_SETTLEMENT

        if is_waiting or row.closed_by_attempt_id == attempt_id:
            row.state = ReservationState.HELD
            row.started_at = None
            row.ended_after = None
            row.ended_by = None
            row.closed_by_attempt_id = None
            row.closed_at = None
            restored.append(row)

    session.flush()
    more_reserved = {
        spool_id: book
        for spool_id, book in load_books(session, {row.spool_id for row in restored}).items()
        if book.balance.reserved_g > books_before[spool_id].balance.reserved_g
    }

    for book in more_reserved.values():
        refuse_retired(book.spool)

    refuse_over_allocation(
        {
            spool_id: book
            for spool_id, book in more_reserved.items()
            if _is_promised_since(book, planned_run_id, freed_at.get(spool_id))
        }
    )

    return restored


def _freed_at(session: Session, rows: Iterable[ReservationRow]) -> Mapping[UUID, datetime]:
    """Per spool, since when this run's reservation no longer kept filament from other runs.

    That is when it was closed, or earlier when a weigh-in already contained the print. A spool
    whose reservation kept counting is left out.
    """
    freed_at: dict[UUID, datetime] = {}

    for row in rows:
        moments = [] if row.closed_at is None else [row.closed_at]

        if row.ended_by is not None:
            weighed_at = session.scalar(
                select(func.min(WeighIn.created_at)).where(
                    WeighIn.spool_id == row.spool_id, WeighIn.measured_at >= row.ended_by
                )
            )
            moments += [] if weighed_at is None else [weighed_at]

        if row.spool_id in freed_at:
            moments.append(freed_at[row.spool_id])
        if moments:
            freed_at[row.spool_id] = min(moments)

    return freed_at


def _is_promised_since(book: SpoolBook, planned_run_id: UUID, freed_at: datetime | None) -> bool:
    """Whether another run got filament of this spool after ``freed_at`` and still needs it."""
    return freed_at is not None and any(
        hold.planned_run_id != planned_run_id
        and hold.created_at > freed_at
        and not is_already_weighed(hold, book.reading)
        for hold in book.holds
    )


def record_run_closed(
    session: Session, changed: Sequence[ReservationRow], attempt_id: UUID
) -> None:
    ended = [row for row in changed if row.state not in ACTIVE_STATES]
    kept = [row for row in changed if row.state in ACTIVE_STATES]
    words = history_text.reservation_closed(
        APP, held_filament(session, ended), held_filament(session, kept), attempt_id
    )
    _record_run_event(
        session,
        "reservation.closed",
        changed,
        sentence=words.sentence,
        detail=words.detail,
        items=words.items,
    )


def record_run_restored(
    session: Session, restored: Sequence[ReservationRow], attempt_id: UUID
) -> None:
    words = history_text.reservation_restored(APP, held_filament(session, restored), attempt_id)
    _record_run_event(
        session,
        "reservation.restored",
        restored,
        sentence=words.sentence,
        detail=words.detail,
        items=words.items,
    )


def _record_run_event(
    session: Session,
    action: str,
    rows: Sequence[ReservationRow],
    *,
    sentence: Wording,
    detail: Wording | None,
    items: tuple[LinkedItem, ...],
) -> None:
    activity.record(
        session,
        ActivityEvent(
            actor=APP,
            action=action,
            target_type="planned_run",
            target_id=rows[0].planned_run_id,
            target_label=rows[0].label,
            sentence=sentence,
            detail=detail,
            items=items,
        ),
    )


def _wait_for_usage(row: ReservationRow, times: AttemptTimes) -> None:
    row.state = ReservationState.AWAITING_SETTLEMENT
    row.started_at = times.started_at
    row.ended_after = times.ended_after
    row.ended_by = times.ended_by
    row.closed_by_attempt_id = None
    row.closed_at = None
