"""Public functions of the printer module. Read-only towards the printer, always."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import InvalidInputError, NotFoundError
from filamentry.printer import alerting, frames, history_text, signals
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contents import contents_of
from filamentry.printer.contracts import (
    ActiveAttempt,
    AttemptContent,
    AttemptOrigin,
    AttemptState,
    AttemptSummary,
    CameraFrame,
)
from filamentry.printer.models import Attempt, Job, Printer


def latest_frame(session: Session, printer_id: UUID) -> CameraFrame | None:
    """The newest stored frame. Check ``received_at``: it can be old."""
    newest = frames.newest_frames(session, printer_id, 1)

    return newest[-1] if newest else None


def recent_frames(
    session: Session, printer_id: UUID, limit: int | None = None
) -> list[CameraFrame]:
    """The short evidence buffer of distinct pictures, oldest first.

    A frozen feed adds nothing, but the newest entry's ``received_at`` keeps moving.
    """
    return frames.newest_frames(
        session, printer_id, limit or get_printer_settings().evidence_frames
    )


def _contents(session: Session, attempt_id: UUID) -> tuple[AttemptContent, ...]:
    return tuple(
        AttemptContent(
            revision_id=row.revision_id, copies=row.copies, good=row.good, failed=row.failed
        )
        for row in contents_of(session, attempt_id)
    )


def active_attempts(session: Session) -> list[ActiveAttempt]:
    """Attempts that were last seen running, on any printer."""
    rows = session.execute(
        select(Attempt, Job)
        .outerjoin(Job, Job.id == Attempt.observed_job_id)
        .where(
            Attempt.state == AttemptState.RUNNING,
            Attempt.printer_id.is_not(None),
            Attempt.merged_into_id.is_(None),
        )
        .order_by(Attempt.started_at, Attempt.id)
    ).all()

    return [
        ActiveAttempt(
            attempt_id=attempt.id,
            printer_id=attempt.printer_id,
            label=attempt.label,
            plate_id=attempt.plate_id,
            contents=_contents(session, attempt.id),
            planned_run_id=attempt.planned_run_id,
            simulated=attempt.simulated,
            started_at=attempt.started_at,
            expected_finish_at=job.expected_finish_at if job else None,
            contents_known=attempt.contents_known,
        )
        for attempt, job in rows
        if attempt.printer_id is not None
    ]


def attempts_for_runs(session: Session, planned_run_ids: Sequence[UUID]) -> list[AttemptSummary]:
    """Every attempt linked to these planned runs, oldest first."""
    attempts = session.scalars(
        select(Attempt)
        .where(Attempt.planned_run_id.in_(planned_run_ids), Attempt.merged_into_id.is_(None))
        .order_by(Attempt.created_at, Attempt.id)
    )

    return [
        AttemptSummary(
            attempt_id=attempt.id,
            planned_run_id=attempt.planned_run_id,
            plate_id=attempt.plate_id,
            contents=_contents(session, attempt.id),
            origin=AttemptOrigin(attempt.origin),
            state=AttemptState(attempt.state),
            simulated=attempt.simulated,
            started_at=attempt.started_at,
            ended_after=attempt.ended_after,
            ended_by=attempt.ended_by,
            usage_confirmed=attempt.usage_confirmed,
            contents_known=attempt.contents_known,
        )
        for attempt in attempts
    ]


def last_status_at(session: Session, attempt_id: UUID) -> datetime | None:
    """The last status that showed this print running, on the printer's clock.

    None for a print that no printer reported. Once the print ended, this is the last status
    before the one that said so.
    """
    attempt = session.get(Attempt, attempt_id)

    if attempt is None or attempt.observed_job_id is None:
        return None

    if attempt.state != AttemptState.RUNNING:
        return attempt.ended_after

    return session.get_one(Job, attempt.observed_job_id).last_seen_at


def get_printer(session: Session, printer_id: UUID, *, lock: bool = False) -> Printer:
    printer = session.get(Printer, printer_id, with_for_update=lock or None)

    if printer is None:
        raise NotFoundError("This printer does not exist.")

    return printer


def present_moment(session: Session, printer_id: UUID) -> datetime:
    """ "Now" for what this printer shows: live readings and camera pictures.

    The recorded demo has its own clock, which runs on from the step it is at. A real printer
    follows the server's clock.
    """
    return signals.printer_now(get_printer(session, printer_id))


def current_step_moment(session: Session, printer_id: UUID) -> datetime:
    """The moment of the step the recorded demo is at, for counting the AI's looks.

    Unlike ``present_moment`` it stands still while no step is read; unlike ``furthest_moment`` it
    goes back when the recording does. For a real printer this is the server's clock.
    """
    return signals.step_reached(get_printer(session, printer_id))


def furthest_moment(session: Session, printer_id: UUID) -> datetime:
    """The latest moment the recorded demo has reached since it was loaded, for slot changes.

    It never goes back and never runs ahead of the last step that was read, so what the owner
    changes now is always the newest. For a real printer this is the server's clock.
    """
    return signals.furthest_reached(get_printer(session, printer_id))


def set_monitoring(
    session: Session,
    actor: Actor,
    printer_id: UUID,
    *,
    paused: bool,
    paused_until: datetime | None = None,
) -> None:
    """Stops or resumes looking. The printer and what it is doing are not touched.

    With ``paused_until`` watching goes on by itself at that moment, on the real clock.
    """
    if paused_until is not None and not paused:
        raise InvalidInputError("Only a pause can have an end.")

    if paused_until is not None and paused_until <= utc_now():
        raise InvalidInputError("Choose an end that is still to come.")

    printer = get_printer(session, printer_id, lock=True)

    if printer.paused == paused and (not paused or printer.paused_until == paused_until):
        return

    was_paused = printer.paused
    ended_at = printer.paused_until if printer.paused else None
    printer.paused = paused
    printer.paused_until = paused_until
    printer.retry_after = None
    printer.camera_retry_after = None

    if paused:
        alerting.close_outages(session, printer, signals.printer_now(printer))

    changes = {"paused": change(was_paused, paused)}

    if ended_at != paused_until:
        changes["paused_until"] = change(_moment(ended_at), _moment(paused_until))

    words = history_text.monitoring_changed(paused=paused)
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="printer.monitoring_paused" if paused else "printer.monitoring_resumed",
            target_type="printer",
            target_id=printer.id,
            target_label=printer.display_name,
            sentence=words.sentence,
            changes=changes,
        ),
    )


def _moment(at: datetime | None) -> str | None:
    return None if at is None else at.isoformat()
