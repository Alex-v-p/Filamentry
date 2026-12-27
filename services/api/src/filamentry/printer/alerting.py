"""What the owner should hear about. Every key names the problem, so a replay adds nothing.

Outages, how a print ended and ready-made findings are here; what the readings of a running print
say is in ``reading_alerts``.
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor, LinkedItem
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import (
    AlertCategory,
    AlertCode,
    AlertPicture,
    AlertPictureOrigin,
    AlertSignal,
    PrintedMeanwhile,
    Severity,
)
from filamentry.core.clock import utc_now
from filamentry.core.signals import CLOCK_TOLERANCE_S, SignalState
from filamentry.imports import service as imports
from filamentry.library import service as library
from filamentry.printer import frames, stretches
from filamentry.printer import signals as printer_signals
from filamentry.printer.config import PrinterSettings, get_printer_settings
from filamentry.printer.contracts import (
    AttemptState,
    CameraFrame,
    Capability,
    CapabilitySupport,
    PrinterStatus,
    RaisedFinding,
    StartKnown,
    StretchKind,
)
from filamentry.printer.history_subject import print_and_models, subject_of
from filamentry.printer.models import (
    Attempt,
    AttemptContentRow,
    Job,
    Observation,
    Printer,
    Stretch,
)
from filamentry.printer.reading_alerts import check_readings as check_readings
from filamentry.printer.reading_alerts import name_of_print

TELEMETRY = "telemetry"
CAMERA = "camera"

CLOCK_WENT_BACK = (
    "The server's clock went back. New status is ignored until it is later than the last one."
)

_WHILE_RUNNING = (
    AlertCategory.NEEDS_ATTENTION,
    AlertCategory.TEMPERATURE,
    AlertCategory.FINISH_SHIFTED,
)

_OUTAGES = {
    TELEMETRY: (
        AlertCategory.TELEMETRY_INTERRUPTED,
        AlertCode.STATUS_LOST,
    ),
    CAMERA: (
        AlertCategory.CAMERA_INTERRUPTED,
        AlertCode.CAMERA_LOST,
    ),
}


def outage_key(stream: str, printer_id: UUID) -> str:
    return f"{stream}:{printer_id}"


def _start_after_unwatched_time(
    session: Session, printer: Printer, at: datetime, settings: PrinterSettings
) -> None:
    """Time in which Filamentry itself did not look is unknown, never part of an outage.

    Every round of the loop notes a look, also one that asks nothing, so the next is always one
    round away. When it comes later, both streams count from it, as if watching begins now. The
    margin is room for a slow round. The wait and the margin together are shorter than any outage
    limit, so what slips through never opens an outage by itself.
    """
    planned_at = alerts.note_look(
        session,
        printer.id,
        recorded_at=None,
        next_look_after_s=settings.poll_s,
    )
    margin = timedelta(seconds=settings.telemetry_stale_s)

    if planned_at is None or utc_now() <= planned_at + margin:
        return

    not_watched_since = at - (utc_now() - planned_at)

    # Else the owner had paused the watching, and it began again only now.
    if printer.watch_started_at is not None and printer.watch_started_at < not_watched_since:
        for stream in (TELEMETRY, CAMERA):
            alerts.was_not_watched(
                session, outage_key(stream, printer.id), since=not_watched_since, until=at
            )

        stretches.was_not_watched(session, printer, not_watched_since, at)

    _forget_good_readings(printer)
    printer.watch_started_at = at


def _tell_when_the_clock_went_back(printer: Printer) -> None:
    """A status older than the last one is ignored, so nothing new shows until the clock is past
    that one again. Without a word the printer would only look out of reach."""
    ahead = timedelta(seconds=CLOCK_TOLERANCE_S)

    if (
        printer.last_observed_at is not None
        and printer.last_observed_at > printer_signals.printer_now(printer) + ahead
    ):
        printer.diagnostics = [*printer.diagnostics, CLOCK_WENT_BACK]


def _follow_recording(
    session: Session, printer: Printer, at: datetime, settings: PrinterSettings
) -> None:
    """A recording waits for its next step, so nothing in it goes unwatched."""
    alerts.note_look(
        session,
        printer.id,
        recorded_at=at,
        next_look_after_s=settings.poll_s,
    )

    # Watching may have begun before the first step was read, by a clock that ran ahead of it.
    if printer.watch_started_at is not None and printer.watch_started_at > at:
        printer.watch_started_at = at


def note_look(
    session: Session,
    printer: Printer,
    at: datetime,
    settings: PrinterSettings,
    *,
    is_answered: bool,
) -> None:
    """Call it for every look, before its readings are judged. A repeated answer is a look too."""
    if not printer.has_recording_clock:
        _start_after_unwatched_time(session, printer, at, settings)

        if is_answered:
            _tell_when_the_clock_went_back(printer)
    elif is_answered and printer.clock_at is not None:
        _follow_recording(session, printer, printer.clock_at, settings)


def note_quiet_round(session: Session, printer: Printer, settings: PrinterSettings) -> None:
    """The loop came by and had nothing to ask: both streams wait, or no picture is needed.

    Filamentry was watching all the same, so the wait is part of an outage. The caller holds the
    printer's row lock.
    """
    # Watching begins with the first look that asks something.
    if printer.paused or printer.watch_started_at is None:
        return

    note_look(session, printer, printer_signals.printer_now(printer), settings, is_answered=False)


def _forget_good_readings(printer: Printer) -> None:
    for stream in (TELEMETRY, CAMERA):
        setattr(printer, f"{stream}_good_since", None)
        setattr(printer, f"{stream}_good_at", None)


def track_outage(
    session: Session,
    printer: Printer,
    stream: str,
    *,
    good: bool,
    at: datetime,
    settings: PrinterSettings,
    printer_answered: bool = False,
) -> None:
    """Opens after the unavailable threshold, closes after a period of good data.

    All instants are those of the observations, so a replay gives the same alerts. Call
    ``note_look`` first. ``printer_answered``: for the camera, whether the same look got a status.
    """
    # A recording that can't be read stands still: that says nothing about the printer in it.
    if printer.has_recording_clock and at != printer.clock_at:
        return

    good_at_field = f"{stream}_good_at"
    since_field = f"{stream}_good_since"
    open_field = f"{stream}_outage_open"
    key = outage_key(stream, printer.id)

    if good:
        since = getattr(printer, since_field) or at
        setattr(printer, since_field, since)
        setattr(printer, good_at_field, at)

        if not getattr(printer, open_field):
            return

        facts = _printed_facts(session, printer, key, since, settings) if stream == CAMERA else None

        if at - since >= timedelta(seconds=settings.recovery_s):
            alerts.resolve(session, key, at, recovered_at=since, facts=facts)
            setattr(printer, open_field, False)
        else:
            alerts.recovering(session, key, since, facts=facts)

        return

    setattr(printer, since_field, None)
    limit_s = (
        settings.telemetry_unavailable_s if stream == TELEMETRY else settings.camera_unavailable_s
    )

    # It belongs to the print that runs now, also when it goes on into the next one (D7).
    attempt = _running_print(session, printer)
    is_printing = {"is_printing": attempt is not None} if stream == CAMERA else {}

    if getattr(printer, open_field):
        # Lost again before the alert closed: the shorter wait that closing needs applies.
        limit_s = settings.recovery_s

        # A print can start after the picture was lost, and then goes by unchecked.
        if is_printing:
            alerts.note_facts(session, key, is_printing)

    last_good = getattr(printer, good_at_field) or printer.watch_started_at or at

    if at - last_good <= timedelta(seconds=limit_s):
        return

    category, code = _OUTAGES[stream]
    # The key names the last good reading, so one gap is reported once.
    alerts.report(
        session,
        AlertSignal(
            finding_key=f"{key}:{last_good.isoformat()}",
            incident_key=key,
            category=category,
            severity=Severity.WARNING,
            title="",
            detail="",
            observed_at=at,
            started_at=last_good,
            printer_id=printer.id,
            attempt_id=None if attempt is None else attempt.id,
            evidence=is_printing,
            about=() if attempt is None else print_and_models(session, attempt),
            code=code,
            simulated=printer.simulated,
            printer_answered=printer_answered,
        ),
    )
    setattr(printer, open_field, True)


def _running_print(session: Session, printer: Printer) -> Attempt | None:
    return session.scalars(
        select(Attempt).where(
            Attempt.printer_id == printer.id,
            Attempt.observed_job_id.is_not(None),
            Attempt.state == AttemptState.RUNNING,
            Attempt.merged_into_id.is_(None),
        )
    ).first()


def _printed_facts(
    session: Session, printer: Printer, key: str, back_at: datetime, settings: PrinterSettings
) -> dict[str, Any]:
    """Whether something printed while there was no picture, over every period of the outage."""
    outage = alerts.unfinished_alert(session, key)

    if outage is None:
        return {}

    found = _printed_between(session, printer, outage.began_at, back_at, settings)
    before = outage.evidence.get("printed_meanwhile", PrintedMeanwhile.NO)

    return {"printed_meanwhile": max(found, before, key=list(PrintedMeanwhile).index)}


def _printed_between(
    session: Session, printer: Printer, began: datetime, ended: datetime, settings: PrinterSettings
) -> PrintedMeanwhile:
    """Only what was seen is certain. Without a status the whole time, nobody knows it was idle."""
    attempts = session.scalars(
        select(Attempt).where(
            Attempt.printer_id == printer.id,
            Attempt.observed_job_id.is_not(None),
            Attempt.merged_into_id.is_(None),
            or_(Attempt.state == AttemptState.RUNNING, Attempt.ended_by > began),
        )
    ).all()

    if any(_was_seen_printing(attempt, began, ended) for attempt in attempts):
        return PrintedMeanwhile.YES

    is_possible = any(_can_have_begun_before(attempt, ended) for attempt in attempts)

    if is_possible or not _was_status_known(session, printer, began, ended, settings):
        return PrintedMeanwhile.UNKNOWN

    return PrintedMeanwhile.NO


def _was_seen_printing(attempt: Attempt, began: datetime, ended: datetime) -> bool:
    if attempt.started_at is None or attempt.started_at >= ended:
        return False

    # An end that nobody saw lies after the last time it was seen printing.
    last_printing_at = attempt.ended_after or attempt.ended_by

    return attempt.state == AttemptState.RUNNING or (
        last_printing_at is not None and last_printing_at > began
    )


def _can_have_begun_before(attempt: Attempt, moment: datetime) -> bool:
    if attempt.start_is == StartKnown.ALREADY_PRINTING:
        return True

    earliest = attempt.started_after or attempt.started_at

    return earliest is None or earliest < moment


def _was_status_known(
    session: Session, printer: Printer, began: datetime, ended: datetime, settings: PrinterSettings
) -> bool:
    """A time without a status before the very first one has no stretch of its own."""
    had_status = session.scalar(
        select(Observation.id)
        .where(
            Observation.printer_id == printer.id,
            Observation.observed_at <= began + timedelta(seconds=settings.telemetry_stale_s),
            Observation.status.is_not(None),
            Observation.status != PrinterStatus.UNKNOWN,
        )
        .limit(1)
    )
    unknown_time = session.scalar(
        select(Stretch.id)
        .where(
            Stretch.printer_id == printer.id,
            Stretch.kind.in_((StretchKind.STATUS_GAP, StretchKind.NOT_WATCHED)),
            Stretch.began_at < ended,
            or_(Stretch.ended_at.is_(None), Stretch.ended_at > began),
        )
        .limit(1)
    )

    return (
        had_status is not None
        and unknown_time is None
        and not _had_unknown_status(session, printer, began, ended)
    )


def _had_unknown_status(
    session: Session, printer: Printer, began: datetime, ended: datetime
) -> bool:
    """The printer answered with a state the app does not know, which may have been a print.

    A missed answer is no such state: the last one stands until it is too old, and from then on it
    is a gap with a stretch of its own.
    """
    # The last one from before still held when the time began.
    held_since = session.scalar(
        select(func.max(Observation.observed_at)).where(
            Observation.printer_id == printer.id,
            Observation.observed_at <= began,
            Observation.status.is_not(None),
        )
    )
    unknown_status = session.scalar(
        select(Observation.id)
        .where(
            Observation.printer_id == printer.id,
            Observation.status == PrinterStatus.UNKNOWN,
            Observation.observed_at >= (held_since or began),
            Observation.observed_at < ended,
        )
        .limit(1)
    )

    return unknown_status is not None


def close_outages(
    session: Session, printer: Printer, at: datetime, *, printer_removed: bool = False
) -> None:
    """Monitoring stopped, by a pause or because the printer left the settings.

    Nobody sees any more whether a problem goes on. That holds for a pause and a temperature of
    the running print too. A moved finish stays during a pause: it says what the printer expected,
    which is still the last thing known. With ``printer_removed``, for an own printer that is no
    longer watched, it closes as well (D7).
    """
    for stream in (TELEMETRY, CAMERA):
        key = outage_key(stream, printer.id)
        alerts.stop_watching(session, key, at, printer_removed=printer_removed)

        # An outage the owner closed while it went on still has to be seen to end.
        setattr(printer, f"{stream}_outage_open", alerts.is_still_there(session, key))

    _forget_good_readings(printer)
    printer.watch_started_at = None
    stretches.stop_watching(session, printer, at)

    categories = [AlertCategory.NEEDS_ATTENTION, AlertCategory.TEMPERATURE]

    if printer_removed:
        categories.append(AlertCategory.FINISH_SHIFTED)
        alerts.stop_watching_visits(session, printer.id, at)

    running = _running_print(session, printer)

    if running is None:
        return

    for category in categories:
        key = f"{category}:{running.id}"
        alerts.stop_watching(session, key, at, printer_removed=printer_removed)


_ENDINGS = {
    AttemptState.FAILED: (
        AlertCategory.PRINTER_FAILURE,
        Severity.CRITICAL,
        AlertCode.PRINT_FAILED,
    ),
    AttemptState.SUCCEEDED: (
        AlertCategory.PRINT_FINISHED,
        Severity.INFO,
        AlertCode.PRINT_FINISHED,
    ),
    AttemptState.ENDED_UNKNOWN: (
        AlertCategory.PRINT_ENDED_UNKNOWN,
        Severity.INFO,
        AlertCode.RESULT_UNKNOWN,
    ),
    AttemptState.CANCELLED: (
        AlertCategory.PRINT_CANCELLED,
        Severity.INFO,
        AlertCode.PRINT_CANCELLED,
    ),
}


def _close_while_running(session: Session, attempt: Attempt, at: datetime) -> None:
    for category in _WHILE_RUNNING:
        alerts.resolve(session, f"{category}:{attempt.id}", at, facts={"print_ended": True})


def _is_running(session: Session, attempt_id: UUID) -> bool:
    attempt = session.get(Attempt, attempt_id)

    return (
        attempt is not None
        and attempt.state == AttemptState.RUNNING
        and attempt.merged_into_id is None
    )


alerts.answer_running_prints_with(_is_running)


def print_result_noted(session: Session, actor: Actor, attempt: Attempt) -> tuple[str, ...]:
    """The owner said how a print ended, possibly one the app still took to be running.

    Safe to repeat. Closes on the printer's clock, like everything the readings raised. Returns the
    values of the alerts that this changed, for the ``ends_undo`` of the entry about the result.
    """
    changed_values = alerts.values_changed_by_result(session, attempt.id)
    printer = session.get(Printer, attempt.printer_id) if attempt.printer_id else None
    at = utc_now() if printer is None else printer_signals.printer_now(printer)

    _close_while_running(session, attempt, at)
    alerts.handle_print_result(session, actor, attempt.id)

    return changed_values


def _as_text(at: datetime | None) -> str | None:
    return None if at is None else at.isoformat()


def attempt_ended(session: Session, attempt: Attempt, at: datetime) -> None:
    """One alert for how the print ended. What only mattered while it ran closes."""
    _close_while_running(session, attempt, at)

    # Without a print nobody needs a picture, so no look may tell the outage about this end.
    if attempt.printer_id is not None:
        alerts.note_facts(session, outage_key(CAMERA, attempt.printer_id), {"is_printing": False})

    ending = _ENDINGS.get(AttemptState(attempt.state))

    if ending is None:
        return

    category, severity, code = ending
    job = session.get(Job, attempt.observed_job_id) if attempt.observed_job_id else None
    key = f"{category}:{attempt.id}"
    alerts.report(
        session,
        AlertSignal(
            finding_key=key,
            incident_key=key,
            category=category,
            severity=severity,
            title="",
            detail="",
            observed_at=at,
            printer_id=attempt.printer_id,
            attempt_id=attempt.id,
            simulated=attempt.simulated,
            evidence={
                "label": attempt.label,
                "print_name": name_of_print(session, attempt),
                "progress_pct": None if job is None else job.last_progress_pct,
                "last_printing_at": _as_text(attempt.ended_after),
                "seen_at": _as_text(attempt.ended_by),
                "duration_s": attempt.elapsed_s,
            },
            about=print_and_models(session, attempt),
            code=code,
        ),
    )


def _attempt_of_job(session: Session, printer_id: UUID, external_id: str | None) -> Attempt | None:
    if external_id is None:
        return None

    return session.scalars(
        select(Attempt)
        .join(Job, Job.id == Attempt.observed_job_id)
        .where(Job.printer_id == printer_id, Job.external_id == external_id)
        .order_by(Job.occurrence.desc())
        .limit(1)
    ).first()


def report_raised(session: Session, printer: Printer, findings: tuple[RaisedFinding, ...]) -> None:
    """Findings that arrive ready-made are labelled scripted: the app detected nothing.

    Each takes the picture of its own moment along. The next picture of the recording stands beside
    an alert that was seen in only one.
    """
    newest = next(iter(frames.newest_frames(session, printer.id, 1)), None) if findings else None

    for finding in findings:
        attempt = _attempt_of_job(session, printer.id, finding.job_external_id)
        subject = attempt.id if attempt else printer.id
        is_of_finding = newest is not None and newest.received_at == finding.observed_at
        reported = alerts.report(
            session,
            AlertSignal(
                finding_key=f"scripted:{printer.id}:{finding.event_key}",
                incident_key=f"visual:{subject}:{finding.incident_name}",
                category=AlertCategory.VISUAL_FAILURE,
                severity=Severity.WARNING,
                title="Possible problem",
                detail=finding.detail,
                observed_at=finding.observed_at,
                printer_id=printer.id,
                attempt_id=attempt.id if attempt else None,
                evidence={
                    "scripted": True,
                    "score": finding.score,
                    # Only what it saw. What the recording advises next is no text of the app.
                    "seen_as": f"{finding.detail.split('. ')[0].removesuffix('.')}.",
                },
                simulated=True,
                problem=finding.problem,
                about=print_and_models(session, attempt) if attempt else (),
                is_scripted=True,
                picture=_picture(newest, finding.score) if newest and is_of_finding else None,
            ),
        )

        if newest is not None and newest.received_at > finding.observed_at:
            alerts.add_picture(session, reported.incident_id, _picture(newest, score=None))


def _picture(frame: CameraFrame, score: float | None) -> AlertPicture:
    return AlertPicture(
        data=frame.data,
        media_type=frame.media_type,
        taken_at=frame.received_at,
        origin=AlertPictureOrigin.RECORDING if frame.simulated else AlertPictureOrigin.OWN_PRINTER,
        score=score,
    )


# --- What the inbox asks --------------------------------------------------------------------------


@dataclass(frozen=True)
class PrintInAlert:
    """A print as an alert shows it, by the names of now."""

    attempt_id: UUID
    name: str | None
    models: tuple[LinkedItem, ...]
    parts: tuple[LinkedItem, ...]
    is_running: bool
    # How it ended by the printer, or by the owner for a print logged by hand.
    state: AttemptState
    # The last time it was seen printing, and the first after its end: the same moment when the end
    # was seen. Both None while it runs.
    ended_after: datetime | None
    ended_by: datetime | None
    # What the owner said about it: a ``contracts.OwnerResult``.
    result: str | None


def prints_in_alerts(session: Session, attempt_ids: Collection[UUID]) -> dict[UUID, PrintInAlert]:
    """The prints that still have a record of their own, whichever printer made them."""
    found = {}

    for attempt in session.scalars(select(Attempt).where(Attempt.id.in_(attempt_ids))):
        items = subject_of(session, attempt).items
        models = tuple(item for item in items if item.kind == "model")
        parts = tuple(item for item in items if item.kind == "part")
        is_running = _is_running(session, attempt.id)
        found[attempt.id] = PrintInAlert(
            attempt_id=attempt.id,
            name=name_of_print(session, attempt),
            models=models,
            parts=parts,
            is_running=is_running,
            state=AttemptState(attempt.state),
            ended_after=None if is_running else attempt.ended_after,
            ended_by=None if is_running else attempt.ended_by,
            result=attempt.owner_result,
        )

    return found


def names_for_search(
    session: Session, attempt_ids: Collection[UUID]
) -> dict[UUID, tuple[str, ...]]:
    """Every name that each print is known by now: its own, and those of its models and parts. A few
    queries, however many prints there are."""
    attempts = session.scalars(select(Attempt).where(Attempt.id.in_(attempt_ids))).all()
    contents = session.scalars(
        select(AttemptContentRow).where(AttemptContentRow.attempt_id.in_(attempt_ids))
    ).all()
    refs = library.revision_refs(session, sorted({row.revision_id for row in contents}))
    plate_ids = sorted({attempt.plate_id for attempt in attempts if attempt.plate_id is not None})
    models = imports.models_of_plates(session, plate_ids) if plate_ids else {}
    model_names = {
        model.id: model.name
        for model in (
            library.model_summaries(session, sorted(set(models.values()))) if models else ()
        )
    }
    found: dict[UUID, list[str | None]] = {attempt.id: [attempt.label] for attempt in attempts}

    for attempt in attempts:
        if attempt.plate_id in models:
            found[attempt.id].append(model_names.get(models[attempt.plate_id]))

    for row in contents:
        # Of a model that is gone, its names of that time.
        named = refs.get(row.revision_id) or row
        found[row.attempt_id] += [named.model_name, named.part_name]

    return {
        attempt_id: tuple(name for name in names if name) for attempt_id, names in found.items()
    }


@dataclass(frozen=True)
class PrinterInAlert:
    """What a printer last said, with its age. ``status`` None: it never gave one."""

    status: str | None
    progress_pct: float | None
    nozzle_c: float | None
    reported_at: datetime | None
    is_fresh: bool
    has_camera: bool
    last_picture_at: datetime | None
    is_picture_fresh: bool


def printer_in_alert(session: Session, printer_id: UUID) -> PrinterInAlert | None:
    printer = session.get(Printer, printer_id)

    if printer is None:
        return None

    settings = get_printer_settings()
    now = printer_signals.printer_now(printer)
    status = printer_signals.read_signal(printer, "status", now, settings, supported=True)
    last_picture_at = frames.last_received_at(session, printer.id)

    def last(name: str) -> Any:
        return (printer.signals.get(name) or {}).get("value")

    return PrinterInAlert(
        status=last("status"),
        progress_pct=last("progress"),
        nozzle_c=last("nozzle"),
        reported_at=printer_signals.last_received_at(printer, "status"),
        is_fresh=status.state is SignalState.FRESH and printer.configured and not printer.paused,
        has_camera=printer.capabilities.get(Capability.CAMERA) != CapabilitySupport.UNSUPPORTED,
        last_picture_at=last_picture_at,
        is_picture_fresh=last_picture_at is not None
        and not printer.camera_missing
        and printer_signals.age_state(
            last_picture_at, now, settings.camera_stale_s, settings.camera_unavailable_s
        )
        is SignalState.FRESH,
    )
