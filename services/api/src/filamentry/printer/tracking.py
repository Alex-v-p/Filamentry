"""Turns a stream of observations into observed jobs and attempts.

Rules: one open observed attempt per printer; a gap, a disconnect or a frozen picture proves
nothing; a job that vanished without a reported end is ``ended_unknown`` with a time range; a
job first seen as finished or failed was a monitoring gap and is not invented.
"""

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.core.signals import SignalState
from filamentry.printer import alerting, facts, filament_use, tracking_history, used_slots
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import (
    AttemptOrigin,
    AttemptState,
    ObservedJob,
    PrinterObservation,
    PrinterStatus,
    StartKnown,
)
from filamentry.printer.history_text import SeenEnd
from filamentry.printer.models import Attempt, Job, Printer
from filamentry.printer.print_identity import (
    ACTIVE,
    elapsed_s,
    is_after_gap,
    is_nameless,
    is_possibly_the_same,
    is_same_print,
    start_of,
)
from filamentry.spools import service as spools

_OUTCOMES = {
    PrinterStatus.FINISHED: AttemptState.SUCCEEDED,
    PrinterStatus.FAILED: AttemptState.FAILED,
    PrinterStatus.CANCELLED: AttemptState.CANCELLED,
}

_NAMELESS = ObservedJob(external_id=None, label=None)

_EXACT_STARTS = (StartKnown.SEEN, StartKnown.FIRST_REPORT)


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

    if not is_nameless(job):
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

    elapsed = None if seen is None else elapsed_s(seen, observation)

    # A look without a time left says nothing about it, like one without a percentage.
    if elapsed is not None:
        job.last_elapsed_s = elapsed

    # Every slot it ever printed from: the printer can go on from another one by itself.
    if seen is not None and seen.channels:
        job.channels = sorted({*(job.channels or ()), *seen.channels})


def _close(session: Session, attempt: Attempt, end: SeenEnd, *, end_seen: bool) -> None:
    attempt.state = end.state
    # An end nobody saw lies between the last time it was seen running and now.
    attempt.ended_after = end.at if end_seen else end.last_printing_at
    attempt.ended_by = end.at

    # A duration is stored only when both ends were seen; otherwise it stays unknown.
    if end_seen and attempt.started_at is not None and attempt.start_is in _EXACT_STARTS:
        attempt.elapsed_s = int((end.at - attempt.started_at).total_seconds())

    session.flush()

    if attempt.planned_run_id is not None:
        # Its plate holds one spool and the print perhaps others: all are locked in one go.
        filament_use.lock_spools(session, attempt.planned_run_id)
        spools.await_settlement(session, attempt.planned_run_id, filament_use.times_of(attempt))

    filament_use.report(session, attempt)

    tracking_history.record_end(session, attempt, end)

    # A count carried over while it was running is reported only now that it has an outcome.
    facts.report_again(session, attempt)
    alerting.attempt_ended(session, attempt, end.at)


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
    start = start_of(session, printer, observation, previous_job)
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

    attempt = Attempt(
        printer_id=printer.id,
        observed_job_id=job.id,
        origin=AttemptOrigin.OBSERVED,
        state=AttemptState.RUNNING,
        label=seen.label,
        simulated=printer.simulated,
        started_at=start.at,
        start_is=start.start_is,
        started_after=start.after,
        joined_late=start.start_is is StartKnown.ALREADY_PRINTING,
        possible_duplicate=is_possibly_the_same(previous_job, seen, observation),
    )
    session.add(attempt)
    filament_use.report(session, attempt)
    tracking_history.record_start(session, attempt, start)

    return attempt


def _note_idle(session: Session, printer: Printer, status: PrinterStatus) -> None:
    """Remembered with the last print: the same name after it is a new print, without a question."""
    latest = _latest_job(session, printer.id) if status == PrinterStatus.IDLE else None

    if latest is not None:
        latest.last_state = str(status)


def end_unwatched(session: Session, printer: Printer, at: datetime) -> None:
    """The printer is not watched any more: its running print ends with an unknown result."""
    attempt = open_attempt(session, printer.id)

    if attempt is None:
        return

    job = session.get_one(Job, attempt.observed_job_id)
    end = SeenEnd(
        state=AttemptState.ENDED_UNKNOWN,
        at=at,
        last_printing_at=job.last_seen_at,
        progress_pct=job.last_progress_pct,
        had_contact=False,
    )
    _close(session, attempt, end, end_seen=False)


def _was_lost(
    observation: PrinterObservation, had_contact: bool, last_look_at: datetime | None
) -> bool:
    """Whether the status comes back after a time in which nobody knew if it still printed."""
    if not had_contact or last_look_at is None:
        return True

    silence_s = (observation.observed_at - last_look_at).total_seconds()

    return silence_s > get_printer_settings().telemetry_stale_s


def track(
    session: Session,
    printer: Printer,
    observation: PrinterObservation,
    *,
    had_contact: bool,
    last_look_at: datetime | None = None,
) -> Attempt | None:
    """Applies one newer observation. Returns the attempt that is running afterwards.

    ``had_contact``: the observation before this one, at ``last_look_at``, had a status.
    """
    before = open_attempt(session, printer.id)
    attempt, has_reported = _follow(
        session, printer, observation, had_contact=had_contact, last_look_at=last_look_at
    )

    _note_slots_in_use(session, attempt, observation)

    # Slots are locked before spools, and telling about a print can have locked spools by now. The
    # next look tells the same about the slots.
    if attempt is before and not has_reported:
        filament_use.end_missing_slots(session, printer, observation)

    return attempt


def _note_slots_in_use(
    session: Session, attempt: Attempt | None, observation: PrinterObservation
) -> None:
    """Only while it really prints: before that, the slot of the last print can still be active."""
    if attempt is None or observation.status.value != PrinterStatus.PRINTING:
        return

    in_use = [one.channel for one in observation.channels.value or () if one.active]
    used_slots.note(session, attempt.id, in_use, observation.observed_at)


def _follow(
    session: Session,
    printer: Printer,
    observation: PrinterObservation,
    *,
    had_contact: bool,
    last_look_at: datetime | None,
) -> tuple[Attempt | None, bool]:
    """The attempt that is running afterwards, and whether ``spools`` was told about a print."""
    status = observation.status.value

    if observation.status.state is not SignalState.FRESH or status in (None, PrinterStatus.UNKNOWN):
        return None, False

    attempt = open_attempt(session, printer.id)
    job = session.get_one(Job, attempt.observed_job_id) if attempt else None
    seen = observation.job

    if status in ACTIVE:
        if attempt is not None and job is not None:
            after_gap = is_after_gap(printer, job, observation, had_contact=had_contact)

            if is_same_print(job, seen, observation, after_gap=after_gap):
                slots_before = job.channels
                _update_job(session, job, seen, observation)
                has_news = (
                    job.channels != slots_before
                    or _was_lost(observation, had_contact, last_look_at)
                    or spools.was_said_to_be_over(session, attempt.id, job.last_seen_at)
                )

                if has_news:
                    filament_use.report(session, attempt)

                return attempt, has_news

            _close(
                session,
                attempt,
                SeenEnd(
                    state=AttemptState.ENDED_UNKNOWN,
                    at=observation.observed_at,
                    last_printing_at=job.last_seen_at,
                    progress_pct=job.last_progress_pct,
                    had_contact=had_contact,
                ),
                end_seen=False,
            )

        previous = _latest_job(session, printer.id)
        started = _start(session, printer, seen or _NAMELESS, observation, previous)

        return started, True

    if attempt is None or job is None:
        _note_idle(session, printer, status)

        return None, False

    outcome = _OUTCOMES.get(status)
    running_until = job.last_seen_at
    progress_pct = job.last_progress_pct
    end_seen = _end_was_seen(
        printer, running_until, observation.observed_at, had_contact=had_contact
    )

    if outcome is not None and is_same_print(job, seen, observation, after_gap=not had_contact):
        _update_job(session, job, seen, observation)
        # Some printers start again at 0 when they stop: how far it came doesn't go back.
        reached = [pct for pct in (progress_pct, job.last_progress_pct) if pct is not None]
        progress_pct = max(reached, default=None)
        job.last_progress_pct = progress_pct
    else:
        # Idle, or another job's result: how this one ended was never seen.
        outcome = AttemptState.ENDED_UNKNOWN
        end_seen = False
        _note_idle(session, printer, status)

    _close(
        session,
        attempt,
        SeenEnd(
            state=outcome,
            at=observation.observed_at,
            last_printing_at=running_until,
            progress_pct=progress_pct,
            had_contact=had_contact,
        ),
        end_seen=end_seen,
    )

    return None, True
