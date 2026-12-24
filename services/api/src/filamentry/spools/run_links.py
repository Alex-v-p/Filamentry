"""Which planned run an attempt was, and undoing a wrong match."""

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError
from filamentry.spools import history_reservation_text, run_outcomes
from filamentry.spools.attempts import active_lines, lock_attempt
from filamentry.spools.contracts import AttemptTimes, ReservationNote, ReservationState
from filamentry.spools.models import AttemptUsage, ReservationRow, Spool
from filamentry.spools.print_contracts import ReturnReservation
from filamentry.spools.reservation_rows import held_filament, lock_runs
from filamentry.spools.stock import lock_spools, mark_stock_changed


def lock_for_settlements(
    session: Session, planned_run_ids: Iterable[UUID], spool_ids: Iterable[UUID]
) -> None:
    """Call this before settling several attempts in one transaction.

    Each settlement locks its own runs and spools. Without this, the spools of two prints would be
    locked in the order of the prints, and another request could end up waiting in a circle.
    """
    runs = set(planned_run_ids)
    lock_runs(session, runs)
    named = set(spool_ids).union(*(run_outcomes.spools_of_run(session, run) for run in runs))

    # A spool that does not exist is refused later, for the one print that names it.
    lock_spools(session, session.scalars(select(Spool.id).where(Spool.id.in_(named))))


def link_run(session: Session, attempt_id: UUID, planned_run_id: UUID) -> ReservationNote:
    """The attempt turned out to be this planned run. Repeating it changes nothing.

    When the attempt is already settled, the run's reservation is closed in the same transaction.
    Writes no history: the note is for the caller's entry about the print.
    """
    with session.begin_nested():
        attempt = lock_attempt(session, attempt_id)

        if link(session, attempt, planned_run_id):
            return close_linked_run(session, attempt)

    return ReservationNote()


def unlink_run(
    session: Session,
    attempt_id: UUID,
    planned_run_id: UUID,
    reservation: ReturnReservation = ReturnReservation.ALWAYS,
) -> ReservationNote:
    """The link was wrong: restore the run's reservation and keep the attempt's settlement.

    Does nothing when the two are not linked, so a late repeat cannot make a printed run plannable
    again. Raises ConflictError (``not_enough_filament``) when the filament was promised to another
    run in the meantime. A reservation that no longer fits because of the confirmed usage itself is
    restored in full, and the spool shows how much is short. Writes no history: the note is for
    the caller's entry about the print.
    """
    with session.begin_nested():
        attempt = lock_attempt(session, attempt_id)

        if attempt.planned_run_id != planned_run_id:
            return ReservationNote()

        lock_runs(session, [planned_run_id])
        attempt.planned_run_id = None

        lock_spools(session, run_outcomes.spools_of_run(session, planned_run_id))
        restored = run_outcomes.restore_reservations(session, planned_run_id, attempt_id)

        if restored.rows:
            mark_stock_changed(session, {row.spool_id for row in restored.rows})

        return history_reservation_text.restored_note(
            held_filament(session, restored.closed),
            held_filament(session, restored.waiting),
        )


def link(session: Session, attempt: AttemptUsage, planned_run_id: UUID | None) -> bool:
    """Returns True when the link is new. Holds the lock on the linked run afterwards."""
    if planned_run_id is None or attempt.planned_run_id == planned_run_id:
        if attempt.planned_run_id is not None:
            lock_runs(session, [attempt.planned_run_id])
        return False

    if attempt.planned_run_id is not None:
        raise ConflictError(
            "This print is already matched to another planned print. Undo that match first.",
            code="attempt_already_linked",
        )

    lock_runs(session, [planned_run_id])
    other = _attempt_of_run(session, planned_run_id)

    if other is not None:
        raise ConflictError(
            "Another print is already matched to this planned print.",
            code="run_already_linked",
            context={"attempt_id": str(other)},
        )

    attempt.planned_run_id = planned_run_id
    session.flush()

    return True


def _attempt_of_run(session: Session, planned_run_id: UUID) -> UUID | None:
    return session.scalar(
        select(AttemptUsage.attempt_id).where(AttemptUsage.planned_run_id == planned_run_id)
    )


def close_run(session: Session, attempt: AttemptUsage) -> list[ReservationRow]:
    """Brings the reservations of the linked run in line with the confirmed usage.

    Returns the ones that changed.
    """
    run_id = _run_to_close(attempt)

    if run_id is None:
        return []

    lock_spools(session, run_outcomes.spools_of_run(session, run_id))
    changed = run_outcomes.close_reservations(
        session,
        run_id,
        run_outcomes.ConfirmedUsage(
            attempt_id=attempt.attempt_id,
            times=AttemptTimes(attempt.started_at, attempt.ended_after, attempt.effective_at),
            lines=active_lines(session, attempt.attempt_id),
        ),
    )

    if changed:
        mark_stock_changed(session, {row.spool_id for row in changed})

    return changed


def close_linked_run(session: Session, attempt: AttemptUsage) -> ReservationNote:
    """``close_run`` for a print that was confirmed earlier, with what to say about it."""
    run_id = _run_to_close(attempt)

    if run_id is None:
        return ReservationNote()

    changed = close_run(session, attempt)
    released = [row for row in changed if row.state == ReservationState.RELEASED]
    used = [row for row in changed if row.state == ReservationState.CONSUMED]
    # Also those that waited already and keep waiting.
    kept = run_outcomes.open_reservations(session, run_id)

    return history_reservation_text.closed_note(
        held_filament(session, released),
        held_filament(session, kept),
        held_filament(session, used),
    )


def _run_to_close(attempt: AttemptUsage) -> UUID | None:
    """Only a confirmed, real print of a planned run says what became of a reservation."""
    if attempt.settlement_number == 0 or attempt.simulated:
        return None

    return attempt.planned_run_id
