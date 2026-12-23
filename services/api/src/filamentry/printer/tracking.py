"""Turns a stream of observations into observed jobs and attempts.

Rules: one open observed attempt per printer; a gap, a disconnect or a frozen picture proves
nothing; a job that vanished without a reported end is ``ended_unknown`` with a time range; a
job first seen as finished or failed was a monitoring gap and is not invented.
"""

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import APP, ActivityEvent
from filamentry.core.signals import SignalState
from filamentry.printer import alerting, facts, matching
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import (
    AttemptOrigin,
    AttemptState,
    ObservedJob,
    PrinterObservation,
    PrinterStatus,
)
from filamentry.printer.models import Attempt, Job, Printer
from filamentry.spools import service as spools

_ACTIVE = (PrinterStatus.PREPARING, PrinterStatus.PRINTING, PrinterStatus.PAUSED)

_OUTCOMES = {
    PrinterStatus.FINISHED: AttemptState.SUCCEEDED,
    PrinterStatus.FAILED: AttemptState.FAILED,
    PrinterStatus.CANCELLED: AttemptState.CANCELLED,
}

_NAMELESS = ObservedJob(external_id=None, label=None)

# How far the start derived from elapsed time may move between two readings of one job.
_START_TOLERANCE = timedelta(minutes=15)


def open_attempt(session: Session, printer_id: object) -> Attempt | None:
    return session.scalars(
        select(Attempt).where(
            Attempt.printer_id == printer_id,
            Attempt.observed_job_id.is_not(None),
            Attempt.state == AttemptState.RUNNING,
            Attempt.merged_into_id.is_(None),
        )
    ).one_or_none()


def _latest_job(session: Session, printer_id: object) -> Job | None:
    return session.scalars(
        select(Job).where(Job.printer_id == printer_id).order_by(Job.last_seen_at.desc()).limit(1)
    ).first()


def _derived_start(job: ObservedJob, observation: PrinterObservation) -> datetime | None:
    remaining_s = observation.remaining_s.value
    nominal_s = job.nominal_duration_s

    if remaining_s is None or nominal_s is None or remaining_s > nominal_s:
        return None

    return observation.observed_at - timedelta(seconds=nominal_s - remaining_s)


def _is_same_number(job: Job, observation: PrinterObservation) -> bool | None:
    """None when the provider does not count its prints."""
    if job.print_number is None or observation.print_number is None:
        return None

    return job.print_number == observation.print_number


def _is_nameless(job: Job) -> bool:
    return job.external_id is None and job.label is None


def _is_same_job(job: Job, seen: ObservedJob | None, observation: PrinterObservation) -> bool:
    """The printer's ID when it has one; otherwise name, progress and start must all agree."""
    is_same_number = _is_same_number(job, observation)

    # A printer that stops naming the job is still printing the same one, unless the provider saw
    # another print begin.
    if seen is None:
        return is_same_number is not False

    progress = observation.progress_pct.value
    previous = job.last_progress_pct

    # Progress that falls back to the start is a new print, also with a reused ID.
    is_printing = observation.status.value in _ACTIVE
    fell_back = progress is not None and previous is not None and progress <= 1 and previous >= 10

    if is_printing and fell_back:
        return False

    if job.external_id is not None and seen.external_id is not None:
        return job.external_id == seen.external_id

    # The provider saw one print end and another begin, whatever they are called.
    if is_same_number is False:
        return False

    # Its name came later than the app waited for it.
    if is_same_number and _is_nameless(job):
        return True

    if job.label != seen.label:
        return False

    start = _derived_start(seen, observation)

    if not is_printing or start is None or job.derived_start_at is None:
        return True

    return abs(start - job.derived_start_at) <= _START_TOLERANCE


def _next_occurrence(session: Session, printer_id: object, external_id: str | None) -> int:
    """How many times the printer used this ID by now, this time included."""
    if external_id is None:
        return 1

    used_before = session.scalar(
        select(func.count(Job.id)).where(
            Job.printer_id == printer_id, Job.external_id == external_id
        )
    )

    return 1 + (used_before or 0)


def _fill_in_name(session: Session, job: Job, seen: ObservedJob | None) -> None:
    """Gives a print that was followed without a name the one that the printer says now."""
    if seen is None or (seen.external_id is None and seen.label is None):
        return

    if not _is_nameless(job):
        return

    job.occurrence = _next_occurrence(session, job.printer_id, seen.external_id)
    job.external_id = seen.external_id
    job.label = seen.label
    job.nominal_duration_s = seen.nominal_duration_s
    job.payload_sha256 = seen.payload_sha256

    for attempt in session.scalars(select(Attempt).where(Attempt.observed_job_id == job.id)):
        # After a merge it can have the name that the owner gave it.
        attempt.label = attempt.label or seen.label


def _update_job(
    session: Session, job: Job, seen: ObservedJob | None, observation: PrinterObservation
) -> None:
    _fill_in_name(session, job, seen)
    job.last_seen_at = observation.observed_at
    job.last_state = str(observation.status.value)

    if observation.progress_pct.value is not None:
        job.last_progress_pct = observation.progress_pct.value

    if observation.remaining_s.value is not None:
        job.expected_finish_at = observation.observed_at + timedelta(
            seconds=observation.remaining_s.value
        )

    if observation.print_number is not None:
        job.print_number = observation.print_number

    if seen is not None:
        job.derived_start_at = _derived_start(seen, observation) or job.derived_start_at


def _record_state(session: Session, attempt: Attempt, previous: str) -> None:
    activity.record(
        session,
        ActivityEvent(
            actor=APP,
            action="attempt.state_changed",
            target_type="attempt",
            target_id=attempt.id,
            target_label=attempt.label,
            summary=f"A print is now {attempt.state.replace('_', ' ')}.",
            changes={"state": {"from": previous, "to": attempt.state}},
            dedupe_key=f"attempt.state_changed:{attempt.id}:{attempt.state}",
        ),
    )


def _close(
    session: Session,
    attempt: Attempt,
    state: AttemptState,
    *,
    running_until: datetime,
    at: datetime,
    end_seen: bool,
) -> None:
    previous = attempt.state
    attempt.state = state
    # An end nobody saw lies between the last time it was seen running and now.
    attempt.ended_after = at if end_seen else running_until
    attempt.ended_by = at

    # A duration is stored only when both ends were seen; otherwise it stays unknown.
    if end_seen and attempt.started_at is not None and not attempt.joined_late:
        attempt.elapsed_s = int((at - attempt.started_at).total_seconds())

    session.flush()
    _record_state(session, attempt, previous)

    if attempt.planned_run_id is not None:
        spools.await_settlement(session, attempt.planned_run_id, matching.times_of(attempt))

    # A count carried over while it was running is reported only now that it has an outcome.
    facts.report_again(session, attempt)
    alerting.attempt_ended(session, attempt, at)


def _end_was_seen(
    printer: Printer, running_until: datetime, at: datetime, *, had_contact: bool
) -> bool:
    """Whether the app was watching when the print ended, up to one look earlier."""
    # The steps of a recording lie minutes apart, so only a gap in the recording counts.
    if printer.simulated:
        return had_contact

    silence_s = (at - running_until).total_seconds()

    return silence_s <= get_printer_settings().telemetry_stale_s


def _start(
    session: Session,
    printer: Printer,
    seen: ObservedJob,
    observation: PrinterObservation,
    previous_job: Job | None,
) -> Attempt:
    job = Job(
        printer_id=printer.id,
        external_id=seen.external_id,
        occurrence=_next_occurrence(session, printer.id, seen.external_id),
        label=seen.label,
        nominal_duration_s=seen.nominal_duration_s,
        payload_sha256=seen.payload_sha256,
        first_seen_at=observation.observed_at,
        last_seen_at=observation.observed_at,
        last_state=str(observation.status.value),
    )
    _update_job(session, job, seen, observation)
    session.add(job)
    session.flush()

    progress = observation.progress_pct.value
    is_part_way = progress is not None and progress > 1

    # Without an ID the name is all there is. With one, the same ID showing up part way is more
    # likely one print that a wrong "idle" cut in two than a second print.
    repeats_previous = previous_job is not None and (
        previous_job.label == seen.label
        if seen.external_id is None
        else is_part_way and previous_job.external_id == seen.external_id
    )
    attempt = Attempt(
        printer_id=printer.id,
        observed_job_id=job.id,
        origin=AttemptOrigin.OBSERVED,
        state=AttemptState.RUNNING,
        label=seen.label,
        simulated=printer.simulated,
        started_at=observation.observed_at,
        joined_late=is_part_way or observation.start_unseen,
        possible_duplicate=repeats_previous,
    )
    session.add(attempt)
    session.flush()
    activity.record(
        session,
        ActivityEvent(
            actor=APP,
            action="attempt.observed",
            target_type="attempt",
            target_id=attempt.id,
            target_label=attempt.label,
            summary=f"{printer.display_name} is printing {seen.label or 'an unnamed job'}.",
            dedupe_key=f"attempt.observed:{attempt.id}",
        ),
    )
    matching.match_automatically(session, attempt)

    return attempt


def _is_shown_again(job: Job, seen: ObservedJob | None, observation: PrinterObservation) -> bool:
    """Whether the printer still shows this job, which no attempt follows any more.

    That holds until the printer was seen without it. After that, the same name is a new print,
    unless the printer's own ID says otherwise.
    """
    # Without a name the provider's count tells the same: it goes up after such a moment.
    if seen is None and _is_same_number(job, observation):
        return True

    seen = seen or _NAMELESS

    if seen.external_id is None and job.last_state not in _ACTIVE:
        return False

    return _is_same_job(job, seen, observation)


def _closed_by_owner(session: Session, job: Job) -> bool:
    """The owner already said how this job ended; the printer still showing it adds nothing."""
    return bool(
        session.scalar(
            select(func.count(Attempt.id)).where(
                Attempt.observed_job_id == job.id, Attempt.closed_by_owner
            )
        )
    )


def track(
    session: Session, printer: Printer, observation: PrinterObservation, *, had_contact: bool
) -> Attempt | None:
    """Applies one newer observation. Returns the attempt that is running afterwards.

    ``had_contact``: the observation before this one had a status.
    """
    status = observation.status.value

    if observation.status.state is not SignalState.FRESH or status in (None, PrinterStatus.UNKNOWN):
        return None

    attempt = open_attempt(session, printer.id)
    job = session.get_one(Job, attempt.observed_job_id) if attempt else None
    seen = observation.job

    if status in _ACTIVE:
        if attempt is not None and job is not None:
            if _is_same_job(job, seen, observation):
                _update_job(session, job, seen, observation)
                return attempt

            _close(
                session,
                attempt,
                AttemptState.ENDED_UNKNOWN,
                running_until=job.last_seen_at,
                at=observation.observed_at,
                end_seen=False,
            )

        latest = _latest_job(session, printer.id)

        if (
            latest is not None
            and _is_shown_again(latest, seen, observation)
            and _closed_by_owner(session, latest)
        ):
            _update_job(session, latest, seen, observation)
            return None

        return _start(session, printer, seen or _NAMELESS, observation, latest)

    if attempt is None or job is None:
        latest = _latest_job(session, printer.id)

        # Remembered for a job without an ID that the owner closed: the next one is a new print.
        if latest is not None:
            latest.last_state = str(status)

        return None

    outcome = _OUTCOMES.get(status)
    running_until = job.last_seen_at
    end_seen = _end_was_seen(
        printer, running_until, observation.observed_at, had_contact=had_contact
    )

    if outcome is not None and _is_same_job(job, seen, observation):
        _update_job(session, job, seen, observation)
    else:
        # Idle, or another job's result: how this one ended was never seen.
        outcome = AttemptState.ENDED_UNKNOWN
        end_seen = False

    _close(
        session,
        attempt,
        outcome,
        running_until=running_until,
        at=observation.observed_at,
        end_seen=end_seen,
    )

    return None
