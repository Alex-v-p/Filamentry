"""Linking an attempt to a plate, its copies and a planned run. Every link can be undone."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP, NO_UNDO, Actor
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.core.plan_port import plan
from filamentry.imports.contracts import PlateRequirement
from filamentry.printer import (
    facts,
    filament_use,
    history,
    history_text,
    pieces,
    print_kind,
    start_estimates,
)
from filamentry.printer.answers import answers_of, contents_changes
from filamentry.printer.contents import known_plate, replace_contents
from filamentry.printer.contracts import AttemptOrigin, AttemptState
from filamentry.printer.history import About
from filamentry.printer.history_reservations import Reservations, ReservedFilament
from filamentry.printer.history_results import Answers
from filamentry.printer.history_subject import PrintSubject, subject_of
from filamentry.printer.models import Attempt, Match
from filamentry.spools import service as spools
from filamentry.spools.contracts import ReservationNote
from filamentry.spools.print_contracts import ReturnReservation

BY_OWNER = "owner"
NOT_IN_LIBRARY = "not_in_library"
NEXT_PLANNED = "next_planned"


def plate_of(session: Session, plate_id: UUID) -> PlateRequirement:
    plate = known_plate(session, plate_id)

    if plate is None:
        raise NotFoundError("This plate does not exist.")

    return plate


def active_match(session: Session, attempt_id: UUID) -> Match | None:
    return session.scalars(
        select(Match).where(Match.attempt_id == attempt_id, Match.undone_at.is_(None))
    ).one_or_none()


def is_free_run(session: Session, attempt: Attempt, planned_run_id: UUID | None) -> bool:
    """Whether no other print is this planned print already."""
    holder = session.scalars(
        select(Attempt.id).where(Attempt.planned_run_id == planned_run_id, Attempt.id != attempt.id)
    ).first()

    return holder is None


def planned_run_for(session: Session, attempt: Attempt, plate_id: UUID | None) -> UUID | None:
    """The planned print that a print of this plate fills when the owner named only the plate: the
    first one the accepted plan still has to start. Whoever names the planned print itself, like
    "Mark as printed" in the planner, doesn't ask this.

    None for a print that ended before the plan was accepted: the plan was made to print the plate
    after that, so it stays planned and keeps its filament.
    """
    if plate_id is None or attempt.outside_plan or attempt.origin == AttemptOrigin.IMPORTED:
        return None

    waiting = plan().planned_plates(session, [plate_id]).get(plate_id, ())
    of_its_kind = [one for one in waiting if one.is_demo == attempt.simulated]

    if not of_its_kind or _ended_before_the_plan(session, attempt):
        return None

    return of_its_kind[0].planned_run_id


def _ended_before_the_plan(session: Session, attempt: Attempt) -> bool:
    # Logged without an end, it ended at the latest when it was logged.
    if attempt.ended_by is None:
        return False

    then = plan().plans_of_print(
        session,
        # Asked for the moment of its end: a print that was still going on may be of the plan.
        started_at=attempt.ended_by,
        ended_at=None,
        # Nobody knows when a demo print ended on the real clock, so a plan that was accepted on
        # that clock is never after it.
        recorded_at=utc_now(),
        is_demo=attempt.simulated,
    )

    return then.at_start is None or not then.at_start.is_accepted_now


def link_run(session: Session, attempt: Attempt, planned_run_id: UUID) -> None:
    if attempt.planned_run_id == planned_run_id:
        return

    # A demo print only fills a sample plate and an own print one of the owner's: spools refuse the
    # other kind. History from before the app never moves a reservation.
    if attempt.origin == AttemptOrigin.IMPORTED:
        raise InvalidInputError(
            "An imported print cannot be a planned print.", code="not_a_real_print"
        )

    if not is_free_run(session, attempt, planned_run_id):
        raise ConflictError(
            "That planned print already belongs to another attempt.", code="run_already_linked"
        )

    if attempt.planned_run_id is not None:
        unlink_run(session, attempt)

    # First what kind of print it is, or spools can't tell that the plate is of the other kind.
    filament_use.report(session, attempt)
    attempt.planned_run_id = planned_run_id
    attempt.outside_plan = False
    session.flush()
    spools.link_run(session, attempt.id, planned_run_id)

    if attempt.state != AttemptState.RUNNING and not attempt.usage_confirmed:
        spools.await_settlement(session, planned_run_id, filament_use.times_of(attempt))


def unlink_run(
    session: Session, attempt: Attempt, reservation: ReturnReservation | None = None
) -> ReservationNote:
    """The plate is to be printed again. ``reservation`` None: a confirmed print used filament that
    the plate would need too, so its reservation only comes back when it still fits."""
    if attempt.planned_run_id is None:
        return ReservationNote()

    if reservation is None:
        reservation = (
            ReturnReservation.IF_IT_FITS if attempt.usage_confirmed else ReturnReservation.ALWAYS
        )

    note = spools.unlink_run(session, attempt.id, attempt.planned_run_id, reservation)
    attempt.planned_run_id = None
    session.flush()

    return note


def _end_active_match(session: Session, attempt: Attempt) -> Match | None:
    match = active_match(session, attempt.id)

    if match is None:
        return None

    match.undone_at = utc_now()
    session.flush()

    return match


def apply_match(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    *,
    plate_id: UUID | None,
    method: str,
    evidence: dict[str, Any] | None = None,
    planned_run_id: UUID | None = None,
    keep_contents: bool = False,
    occurred_at: datetime | None = None,
    record_event: bool = True,
) -> UUID | None:
    """Links the print and returns the entry of it. A planned print that another print is already
    stays with that one: this print is then linked to the plate only.

    ``plate_id`` None says that the job is not in the library, which is a valid answer.

    ``keep_contents`` leaves the attempt's own contents alone instead of taking the plate's.
    ``occurred_at`` is for a link the app made by itself, on the clock of the printer.
    ``record_event`` False: it is part of something that the caller records.
    """
    if plate_id is not None:
        print_kind.refuse_other_kind(session, attempt, plate_of(session, plate_id).model_id)

    if planned_run_id is not None and not is_free_run(session, attempt, planned_run_id):
        planned_run_id = None

    # Also without a planned run: taking back a fit locks the model, and spools go before models.
    filament_use.lock_spools(session, attempt.planned_run_id, planned_run_id)
    current = active_match(session, attempt.id)
    before = _link_of(session, attempt, current, planned_run_id)

    # Confirming the same answer again keeps the contents, the counted results and the run link.
    is_same_answer = (
        current is not None
        and current.plate_id == plate_id
        and (plate_id is not None or current.method == method)
    )

    if current is not None and is_same_answer:
        if planned_run_id is None or planned_run_id == attempt.planned_run_id:
            return None

        link_run(session, attempt, planned_run_id)
    else:
        _replace_match(
            session,
            actor,
            attempt,
            Match(
                attempt_id=attempt.id,
                plate_id=plate_id,
                method=method,
                evidence=evidence or {},
                confirmed_by="app" if actor == APP else "owner",
            ),
            planned_run_id=planned_run_id,
            keep_contents=keep_contents,
        )

    if not record_event:
        return None

    ended = [history.link(attempt.id)]

    # Another answer replaced the contents, and what was counted before is gone.
    if not is_same_answer:
        ended += [history.contents(attempt.id), history.pieces(attempt.id)]

    return _record_linked(session, actor, attempt, before, ended, occurred_at)


def _replace_match(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    match: Match,
    *,
    planned_run_id: UUID | None,
    keep_contents: bool,
) -> None:
    plate = None if match.plate_id is None else plate_of(session, match.plate_id)

    # A planned run belongs to the answer it was linked under: a new answer releases it.
    if _end_active_match(session, attempt) is not None and attempt.planned_run_id != planned_run_id:
        unlink_run(session, attempt)

    session.add(match)
    attempt.plate_id = match.plate_id
    start_estimates.keep(session, attempt)

    if not keep_contents:
        copies = {}

        # A job outside the library certainly holds nothing from it.
        known = plate is None

        if plate is not None and plate.contents_known:
            copies = {item.revision_id: item.copies for item in plate.contents}
            # An object that nobody linked yet can be another copy of any part.
            known = not plate.unassigned_objects

        # The fits it gave were about the parts of the old answer.
        facts.take_back_fits(session, actor, attempt)
        replace_contents(session, attempt, copies, known=known)
        pieces.follow_the_result(session, attempt)

    filament_use.report(session, attempt)

    if planned_run_id is not None:
        link_run(session, attempt, planned_run_id)

    facts.report_again(session, attempt)


def link_by_itself(
    session: Session, attempt_id: UUID, plate_id: UUID, planned_run_id: UUID
) -> bool:
    """For the planner: the only link that the app makes without asking. The name of the file is
    that of the next planned plate. False: the owner answered already, or it can't be this plate.
    """
    attempt = session.get(Attempt, attempt_id, with_for_update=True, populate_existing=True)

    if attempt is None or attempt.merged_into_id is not None or attempt.removed_at is not None:
        return False

    if attempt.outside_plan:
        return False

    if active_match(session, attempt.id) is not None or attempt.origin != AttemptOrigin.OBSERVED:
        return False

    if not is_free_run(session, attempt, planned_run_id):
        return False

    if _is_of_other_kind(session, attempt, plate_id):
        return False

    apply_match(
        session, APP, attempt, plate_id=plate_id, method=NEXT_PLANNED, planned_run_id=planned_run_id
    )

    return True


def undo_match(session: Session, actor: Actor, attempt: Attempt) -> UUID | None:
    """Also releases the planned run, which a print logged by name can have without a match."""
    match = active_match(session, attempt.id)

    if match is None and attempt.planned_run_id is None:
        return None

    # Spools go before models, as in ``apply_match``.
    filament_use.lock_spools(session, attempt.planned_run_id)
    before = _link_of(session, attempt, match, None)
    _end_active_match(session, attempt)
    unlink_run(session, attempt)
    attempt.plate_id = None
    start_estimates.keep(session, attempt)
    facts.take_back_fits(session, actor, attempt)
    replace_contents(session, attempt, {}, known=False)
    filament_use.report(session, attempt)
    facts.report_again(session, attempt)

    reservations = _reservations_after(session, attempt, before)

    if match is not None and match.plate_id is None:
        words = history_text.model_question_opened(actor, before.subject, reservations)
    else:
        words = history_text.print_unlinked(actor, before.subject, reservations)

    return history.log(
        session,
        actor,
        "attempt.unmatched",
        attempt,
        About(
            before.subject,
            (*reservations.spools, *history.used_spools(session, attempt)),
            history.run_items(session, before.run_id),
        ),
        words,
        changes=_link_changes(session, attempt, before),
        undo=history.while_unchanged(history.link(attempt.id), history.contents(attempt.id)),
        ends_undo=history.changed(
            history.link(attempt.id), history.contents(attempt.id), history.pieces(attempt.id)
        ),
    )


def _is_of_other_kind(session: Session, attempt: Attempt, plate_id: UUID) -> bool:
    plate = known_plate(session, plate_id)

    return plate is None or print_kind.is_of_other_kind(session, attempt, plate.model_id)


# --- History --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Link:
    """What a print was linked to before a change."""

    subject: PrintSubject
    plate_id: UUID | None
    run_id: UUID | None
    # With the counts, which other contents drop.
    answers: Answers
    reserved: Sequence[ReservedFilament]
    # What the planned print that it is about to be linked to keeps.
    reserved_for_next: Sequence[ReservedFilament]


def _link_of(
    session: Session, attempt: Attempt, match: Match | None, next_run_id: UUID | None
) -> _Link:
    return _Link(
        subject=subject_of(session, attempt),
        plate_id=None if match is None else match.plate_id,
        run_id=attempt.planned_run_id,
        answers=answers_of(session, attempt),
        reserved=history.reserved_for(session, attempt.planned_run_id),
        reserved_for_next=history.reserved_for(session, next_run_id),
    )


def _reservations_after(session: Session, attempt: Attempt, before: _Link) -> Reservations:
    """The old planned print gets its filament back; the new one keeps it while use is unknown."""
    if before.run_id == attempt.planned_run_id:
        return Reservations()

    returned = history.came_back(before.reserved, history.reserved_for(session, before.run_id))
    reserved_now = history.reserved_for(session, attempt.planned_run_id)

    if attempt.state == AttemptState.RUNNING:
        return Reservations(returned=returned)

    still_there = {one.spool.id for one in (*reserved_now, *returned)}
    still_there |= {spool.id for spool in history.used_spools(session, attempt)}

    return Reservations(
        kept=reserved_now,
        returned=returned,
        unused=[one for one in before.reserved_for_next if one.spool.id not in still_there],
    )


def _record_linked(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    before: _Link,
    ended: Sequence[str],
    occurred_at: datetime | None,
) -> UUID:
    """``ended``: the values that changed."""
    subject = subject_of(session, attempt)
    reservations = _reservations_after(session, attempt, before)
    others = (
        *history.run_items(session, attempt.planned_run_id, before.run_id),
        *before.subject.items,
    )

    if subject.model is None:
        words = history_text.print_without_model(actor, subject, reservations)
    else:
        words = history_text.print_linked(actor, subject, reservations)

    undo = NO_UNDO

    # What the app linked by itself is changed on the print.
    if actor != APP:
        undo = history.while_unchanged(history.link(attempt.id), history.contents(attempt.id))

    return history.log(
        session,
        actor,
        "attempt.matched",
        attempt,
        About(subject, (*reservations.spools, *history.used_spools(session, attempt)), others),
        words,
        changes=_link_changes(session, attempt, before),
        undo=undo,
        ends_undo=history.changed(*ended),
        occurred_at=occurred_at,
    )


def _link_changes(session: Session, attempt: Attempt, before: _Link) -> dict[str, Any]:
    changes = {"plate_id": change(_text(before.plate_id), _text(attempt.plate_id))}

    if before.run_id != attempt.planned_run_id:
        changes["planned_run_id"] = change(_text(before.run_id), _text(attempt.planned_run_id))

    return {**changes, **contents_changes(before.answers, answers_of(session, attempt))}


def _text(value: UUID | None) -> str | None:
    return None if value is None else str(value)
