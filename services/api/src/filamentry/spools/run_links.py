"""Which planned run an attempt was, and undoing a wrong match."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError
from filamentry.spools import run_outcomes
from filamentry.spools.attempts import active_lines, lock_attempt
from filamentry.spools.contracts import AttemptTimes
from filamentry.spools.models import AttemptUsage
from filamentry.spools.reservation_rows import lock_runs
from filamentry.spools.stock import lock_spools, mark_stock_changed


def link_run(session: Session, attempt_id: UUID, planned_run_id: UUID) -> None:
    """The attempt turned out to be this planned run. Repeating it changes nothing.

    When the attempt is already settled, the run's reservation is closed in the same transaction.
    """
    with session.begin_nested():
        attempt = lock_attempt(session, attempt_id)

        if link(session, attempt, planned_run_id):
            close_run(session, attempt, record_event=True)


def unlink_run(session: Session, attempt_id: UUID, planned_run_id: UUID) -> None:
    """The link was wrong: restore the run's reservation and keep the attempt's settlement.

    A run can wait for the usage of an attempt that this module was never told about by
    ``link_run``; that wait is undone too. Does nothing when another attempt is the run now, or
    when the two were not linked. Raises ConflictError (``not_enough_filament``) when the filament
    has been promised elsewhere.
    """
    with session.begin_nested():
        attempt = lock_attempt(session, attempt_id)

        lock_runs(session, [planned_run_id])

        if _attempt_of_run(session, planned_run_id) not in (None, attempt_id):
            return

        if attempt.planned_run_id == planned_run_id:
            attempt.planned_run_id = None

        lock_spools(session, run_outcomes.spools_of_run(session, planned_run_id))
        restored = run_outcomes.restore_reservations(session, planned_run_id, attempt_id)

        if restored:
            mark_stock_changed(session, restored)
            run_outcomes.record_run_restored(session, planned_run_id)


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


def close_run(session: Session, attempt: AttemptUsage, *, record_event: bool) -> None:
    """Brings the reservations of the linked run in line with the confirmed usage."""
    if attempt.planned_run_id is None or attempt.settlement_number == 0 or attempt.simulated:
        return

    lock_spools(session, run_outcomes.spools_of_run(session, attempt.planned_run_id))
    changed = run_outcomes.close_reservations(
        session,
        attempt.planned_run_id,
        run_outcomes.ConfirmedUsage(
            attempt_id=attempt.attempt_id,
            times=AttemptTimes(attempt.started_at, attempt.ended_after, attempt.effective_at),
            lines=active_lines(session, attempt.attempt_id),
        ),
    )

    if changed:
        mark_stock_changed(session, changed)

        if record_event:
            run_outcomes.record_run_closed(session, attempt.planned_run_id)
