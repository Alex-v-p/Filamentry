"""Writing down what the owner says about a print, through ``printer``. Nothing reaches a printer.

ASSUMPTION(print-log-export): ``printer.service`` doesn't offer these acts yet, because it is
imported by the files that hold them. This is the one place in the planner that knows where they
are, so it is the only one that changes when they get a public place.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor, LinkedItem, Wording
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.signals import Provenance
from filamentry.printer import attempts, form_facts, history, print_acts, undoing
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState
from filamentry.printer.history_subject import subject_of
from filamentry.printer.models import Attempt, Match, UndoStep
from filamentry.printer.requests import confirmation_of, new_attempt_of
from filamentry.printer.saved_form import Confirmation
from filamentry.printer.schemas import (
    MAX_CONTENTS,
    AttemptReference,
    ConfirmRequest,
    LogAttemptRequest,
    RecordRunRequest,
)
from filamentry.spools.contracts import UsageLine


def write_start(
    session: Session,
    actor: Actor,
    *,
    plate_id: UUID,
    run_id: UUID,
    started_at: datetime,
    spools: Mapping[int, UUID],
) -> tuple[UUID, UUID]:
    """A print the owner started, on the spools he named by colour. Gives it and its entry."""
    lines = tuple(
        UsageLine(spool_id, channel, None, Provenance.MANUAL)
        for channel, spool_id in sorted(spools.items())
    )
    done = print_acts.log(
        session,
        actor,
        NewAttempt(
            AttemptState.RUNNING,
            plate_id=plate_id,
            planned_run_id=run_id,
            started_at=started_at,
            form=Confirmation(lines=lines),
        ),
        f"planner:started:{run_id}",
    )

    return done.attempt.id, _entry_of(session, done.attempt.id)


def link(session: Session, actor: Actor, attempt_id: UUID, *, plate_id: UUID, run_id: UUID) -> UUID:
    attempt = attempts.get_attempt(session, attempt_id, lock=True)
    print_acts.link(
        session, actor, attempt_id, attempt.version, plate_id=plate_id, planned_run_id=run_id
    )

    return _entry_of(session, attempt_id)


def planned_run_of(session: Session, attempt_id: UUID) -> UUID | None:
    """The plate of the planner that this print is."""
    return attempts.get_attempt(session, attempt_id).planned_run_id


def was_ever_linked(session: Session, attempt_id: UUID) -> bool:
    """Also when that was undone: then the owner said that it is something else."""
    found = select(Match.id).where(Match.attempt_id == attempt_id).limit(1)

    return session.scalar(found) is not None


@dataclass(frozen=True)
class PrintThen:
    """A print that ran at some moment. ``ended_by`` None: it still does, or nobody saw its end."""

    attempt_id: UUID
    planned_run_id: UUID | None
    ended_by: datetime | None


def running_at(session: Session, moment: datetime, *, with_demo: bool) -> list[PrintThen]:
    wanted = select(Attempt.id, Attempt.planned_run_id, Attempt.ended_by).where(
        Attempt.started_at <= moment,
        or_(Attempt.ended_by.is_(None), Attempt.ended_by > moment),
        Attempt.merged_into_id.is_(None),
        Attempt.removed_at.is_(None),
    )

    if not with_demo:
        wanted = wanted.where(Attempt.simulated.is_(False))

    return [
        PrintThen(attempt_id, planned_run_id, ended_by)
        for attempt_id, planned_run_id, ended_by in session.execute(wanted)
    ]


def called(session: Session, attempt_id: UUID) -> tuple[Wording, tuple[LinkedItem, ...]]:
    """How the history names this print, and everything it belongs to."""
    subject = subject_of(session, attempts.get_attempt(session, attempt_id))

    return subject.print_of, (subject.print, *subject.items)


def undo_act(session: Session, actor: Actor, event_id: UUID) -> bool:
    """Takes back a start or a link by its entry. False: the entry is of something else."""
    step_id = session.scalar(select(UndoStep.id).where(UndoStep.event_id == event_id))

    if step_id is None:
        return False

    undoing.undo(session, actor, step_id)

    return True


def _entry_of(session: Session, attempt_id: UUID) -> UUID:
    entry = history.newest_entry(session, attempt_id)
    assert entry is not None  # noqa: S101 - the act was just written down

    return entry.id


def record(
    session: Session,
    actor: Actor,
    run_id: UUID,
    plate_id: UUID,
    request: RecordRunRequest,
    key: str,
) -> AttemptReference:
    """The planner lock serializes two devices reporting the same copy."""
    attempt = session.scalar(
        select(Attempt)
        .where(Attempt.planned_run_id == run_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if request.planned_run_id not in (None, run_id) or request.plate_id not in (None, plate_id):
        raise ConflictError("This plate changed. Check the queue before saving.")
    if request.attempt_id is not None and (not attempt or request.attempt_id != attempt.id):
        raise ConflictError("This print belongs to another plate. Check the queue.")

    fields = request.model_dump(exclude_unset=True, exclude={"action", "attempt_id", "version"})
    if len(request.contents or ()) > MAX_CONTENTS:
        raise InvalidInputError(f"Use at most {MAX_CONTENTS} parts.")

    starting = request.action == "started"
    if starting and (
        request.photo
        or request.contents
        or any(line.grams is not None for line in request.lines or ())
    ):
        raise InvalidInputError("Save the start first. Add pieces, grams or a photo on the print.")
    if attempt is None:
        if request.version is not None or request.corrects is not None:
            raise ConflictError("This plate no longer has that print. Check the queue.")

        fields.update(plate_id=plate_id, planned_run_id=run_id)
        if starting:
            fields["status"] = "started"
        else:
            fields["result"] = request.action
        new = new_attempt_of(session, LogAttemptRequest.model_validate(fields))
        done = print_acts.log(session, actor, replace(new, quick_defaults=True), key)
    else:
        if starting or attempt.plate_id != plate_id or attempt.removed_at is not None:
            raise ConflictError("This plate already has a print. Check it before saving.")
        if attempt.owner_result is not None and (
            request.attempt_id is None or request.version is None
        ):
            raise ConflictError("This print already has a result. Open it to make a change.")

        version = request.version if request.version is not None else attempt.version
        attempt.check_version(version)
        form_facts.check_basis(session, attempt, request.basis)
        if "started_at" in fields or "ended_at" in fields:
            fields["times"] = {
                "started_at": fields.pop("started_at", attempt.started_at),
                "ended_at": fields.pop("ended_at", attempt.ended_after),
            }
        fields.update(result=request.action, version=version, patch=True)
        body = ConfirmRequest.model_validate(fields)
        form = confirmation_of(session, attempt, body)
        done = print_acts.save_result(session, actor, attempt.id, version, form, key)

    return AttemptReference(
        id=done.attempt.id,
        undo_id=done.undo_id,
        plan_changed_at_start=done.attempt.plan_changed_at_start,
    )
