"""Which planned run an attempt was, and undoing a wrong match."""

from collections.abc import Iterable
from dataclasses import replace
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError
from filamentry.spools import history_reservation_text, run_outcomes
from filamentry.spools.attempts import active_lines, lock_attempt
from filamentry.spools.contracts import AttemptTimes, ReservationNote, ReservationState
from filamentry.spools.models import AttemptUsage, ReservationRow, Spool
from filamentry.spools.print_contracts import ReturnReservation
from filamentry.spools.reservation_rows import held_filament, lock_runs, rows_of_runs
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
    Writes no history: the note is for the caller's entry about the print. A demo print only fills
    a sample plate, and any other print the owner's own (``other_kind_of_plate``). What came free
    when this print was unlinked from a run that was given up is held again, when it still fits.
    """
    with session.begin_nested():
        attempt = lock_attempt(session, attempt_id)

        # A print is told to be a demo print or not with its report, or with its usage.
        is_kind_known = attempt.uses is not None or attempt.settlement_number > 0

        if link(session, attempt, planned_run_id, is_kind_known=is_kind_known):
            lock_spools(session, run_outcomes.spools_of_run(session, planned_run_id))
            held_again = run_outcomes.take_up_again(session, planned_run_id, attempt_id)

            if held_again:
                mark_stock_changed(session, held_again)

            return close_linked_run(session, attempt)

    return ReservationNote()


def unlink_run(
    session: Session,
    attempt_id: UUID,
    planned_run_id: UUID,
    reservation: ReturnReservation = ReturnReservation.ALWAYS,
) -> ReservationNote:
    """The link was wrong: give the plate its reservation back and keep the attempt's settlement.

    Does nothing when the two are not linked, so a late repeat cannot make a printed run plannable
    again. Never refuses: ``reservation`` says what happens when the filament is gone by now, and
    the answer how much is short. What always waited for usage goes back to the plate in any case.
    Writes no history: the note is for the caller's entry about the print.

    To remove a print, call this last: after ``void_usage``, so that its grams are back, and after
    the report that it is removed, so that it holds nothing itself.
    """
    with session.begin_nested():
        attempt = lock_attempt(session, attempt_id)

        if attempt.planned_run_id != planned_run_id:
            return ReservationNote()

        lock_runs(session, [planned_run_id])
        attempt.planned_run_id = None
        session.flush()

        lock_spools(session, run_outcomes.spools_of_run(session, planned_run_id))
        restored = run_outcomes.restore_reservations(
            session, planned_run_id, attempt_id, reservation
        )

        if restored.changed_spools:
            mark_stock_changed(session, restored.changed_spools)

        note = history_reservation_text.restored_note(
            held_filament(session, restored.closed),
            held_filament(session, restored.waiting),
        )

        return replace(
            note,
            restored=restored.is_restored,
            short_g=restored.short_g,
        )


def link(
    session: Session,
    attempt: AttemptUsage,
    planned_run_id: UUID | None,
    *,
    is_kind_known: bool = True,
) -> bool:
    """Returns True when the link is new. Holds the lock on the linked run afterwards."""
    if planned_run_id is None or attempt.planned_run_id == planned_run_id:
        if attempt.planned_run_id is not None:
            lock_runs(session, [attempt.planned_run_id])

            # The link can be older than what is known about the print.
            if is_kind_known:
                refuse_other_kind_of_plate(session, attempt, attempt.planned_run_id)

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

    if is_kind_known:
        refuse_other_kind_of_plate(session, attempt, planned_run_id)

    attempt.planned_run_id = planned_run_id
    session.flush()

    return True


def refuse_other_kind_of_plate(
    session: Session, attempt: AttemptUsage, planned_run_id: UUID
) -> None:
    kinds = {row.simulated for row in rows_of_runs(session, [planned_run_id])}

    if (not attempt.simulated) in kinds:
        raise ConflictError(
            "A demo print can't fill a plate of your own, and your own print can't fill a sample"
            " plate.",
            code="other_kind_of_plate",
        )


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
    """Only a confirmed print of a planned run says what became of a reservation."""
    return attempt.planned_run_id if attempt.is_settled else None
