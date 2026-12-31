"""Public functions of the printer module. Read-only towards the printer, always."""

from collections.abc import Collection, Sequence
from datetime import datetime, time, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import APP, ActivityEvent, Actor
from filamentry.activity.sentences import change
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import PrinterSource
from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.errors import InvalidInputError, NotFoundError
from filamentry.core.settings import get_settings
from filamentry.core.signals import Reading, SignalState
from filamentry.printer import (
    alerting,
    contents,
    filament_use,
    frames,
    from_weighing,
    history_text,
    holds,
    matching,
    pieces_later,
    print_filaments,
    registry,
    results,
    same_print,
    signals,
    slots_reported,
    start_estimates,
    stretches,
)
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import (
    ActiveAttempt,
    AttemptContent,
    AttemptOrigin,
    AttemptState,
    AttemptSummary,
    CameraFrame,
    Capability,
    CapabilitySupport,
    OwnerResult,
    PauseLength,
    PrintAnswers,
    ReportedSlots,
    SourceKind,
    SourceState,
)
from filamentry.printer.models import Attempt, Job, Printer
from filamentry.printer.own_slots import OWN_CHANNELS
from filamentry.printer.saved_form import as_usage

# Prints that hold filament: the material check and later the planner go by it.
unsettled_prints = holds.unsettled_prints

# What the owner says about the pieces of a print later on (D10, "Counting").
was_printed = pieces_later.was_printed
lock_prints_with_unknown_contents = pieces_later.lock_prints_with_unknown_contents
fill_contents = pieces_later.fill_contents
add_named_piece = pieces_later.add_named_piece
mark_failed_later = pieces_later.mark_failed_later

# Before relying on what is free (a new plan, a weighing), and after a change in ``spools`` that
# this module didn't make: a weighing, a slot change or an undo.
report_open_prints = filament_use.report_open_prints
read_open_usage = filament_use.read_open_usage

# Before ``spools`` changes the usage of prints: prints are locked first everywhere.
hold_prints = filament_use.hold_prints

# "Yes" on "Save the 44 g with that print?", and taking both back.
confirm_from_weighing = from_weighing.confirm_from_weighing
undo_with_print = from_weighing.undo_with_print

# For the planner, which is the only one that knows the next planned plate.
link_by_itself = matching.link_by_itself

# What happened during a print: gaps, pauses, times nobody watched, sudden changes and errors.
stretches_of = stretches.stretches_of

# The place of a weighing in the history of a sample spool.
demo_moment = slots_reported.demo_moment

# For ``catalogue``, before a model is deleted for good: its prints stay, with their names.
keep_names = contents.keep_names

# Before it is judged whether a model is printing now, to archive or delete it.
hold_running_contents = contents.hold_running_contents

# For ``inbox``: the print and the printer of an alert, by the names and readings of now.
prints_in_alerts = alerting.prints_in_alerts
names_for_search = alerting.names_for_search
printer_in_alert = alerting.printer_in_alert

# How many slots there are at least, whatever was reported.
FEWEST_SLOTS = len(OWN_CHANNELS)

# When "until tomorrow" is over.
_MORNING = time(7)

_SOURCE_KINDS = {
    PrinterSource.OFF: SourceKind.OFF,
    PrinterSource.DEMO: SourceKind.DEMO,
    PrinterSource.CC2: SourceKind.OWN,
}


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
        for row in contents.contents_of(session, attempt_id)
    )


def unassigned_print_ids(session: Session) -> list[UUID]:
    """Manual prints that can be assigned from the filament page, newest first."""
    attempts = session.execute(
        select(Attempt.id, Attempt.usage_lines, Attempt.waiting_result)
        .where(
            Attempt.origin == AttemptOrigin.MANUAL,
            Attempt.removed_at.is_(None),
            Attempt.merged_into_id.is_(None),
            Attempt.state != AttemptState.RUNNING,
            or_(Attempt.usage_confirmed.is_(False), Attempt.settlement_complete.is_(False)),
        )
        .order_by(Attempt.created_at.desc(), Attempt.id)
    )
    return [
        identity
        for identity, usage, waiting in attempts
        for lines in [(waiting or {}).get("lines") or usage]
        if not lines
        or any(
            line.get("spool_id") is None
            and (line.get("grams") is None or Decimal(line["grams"]) != 0)
            for line in lines
        )
    ]


def running_manual(session: Session) -> list[Attempt]:
    return list(
        session.scalars(
            select(Attempt)
            .where(
                Attempt.origin == AttemptOrigin.MANUAL,
                Attempt.state == AttemptState.RUNNING,
                Attempt.merged_into_id.is_(None),
                Attempt.removed_at.is_(None),
            )
            .order_by(Attempt.created_at.desc(), Attempt.id)
        )
    )


def active_attempts(session: Session) -> list[ActiveAttempt]:
    """Attempts that were last seen running, on any printer."""
    rows = session.execute(
        select(Attempt, Printer)
        .join(Printer, Printer.id == Attempt.printer_id)
        .where(
            Attempt.state == AttemptState.RUNNING,
            Attempt.merged_into_id.is_(None),
            Attempt.removed_at.is_(None),
        )
        .order_by(Attempt.started_at, Attempt.id)
    ).all()

    return [_active_attempt(session, attempt, printer) for attempt, printer in rows]


def _active_attempt(session: Session, attempt: Attempt, printer: Printer) -> ActiveAttempt:
    now = signals.printer_now(printer)
    settings = get_printer_settings()
    remaining = signals.read_signal(
        printer,
        "remaining",
        now,
        settings,
        supported=printer.capabilities.get(Capability.ETA) != CapabilitySupport.UNSUPPORTED,
    )
    progress = signals.read_signal(
        printer,
        "progress",
        now,
        settings,
        supported=printer.capabilities.get(Capability.PROGRESS) != CapabilitySupport.UNSUPPORTED,
    )

    return ActiveAttempt(
        attempt_id=attempt.id,
        printer_id=printer.id,
        label=attempt.label,
        plate_id=attempt.plate_id,
        contents=_contents(session, attempt.id),
        planned_run_id=attempt.planned_run_id,
        simulated=attempt.simulated,
        started_at=attempt.started_at,
        expected_finish_at=signals.fresh_finish_at(remaining) if attempt.observed_job_id else None,
        contents_known=attempt.contents_known,
        progress_pct=Reading[float].model_validate(progress.model_dump()),
    )


def attempts_for_runs(session: Session, planned_run_ids: Sequence[UUID]) -> list[AttemptSummary]:
    """Every attempt linked to these planned runs, oldest first."""
    return _summaries(session, Attempt.planned_run_id.in_(planned_run_ids))


def attempts_for_plates(session: Session, plate_ids: Collection[UUID]) -> list[AttemptSummary]:
    """Every attempt of these plates, oldest first: also a confirmed one, and one that is no
    planned run. Without those that were removed."""
    return _summaries(session, Attempt.plate_id.in_(plate_ids), Attempt.removed_at.is_(None))


def _summaries(session: Session, *conditions: ColumnElement[bool]) -> list[AttemptSummary]:
    attempts = session.scalars(
        select(Attempt)
        .where(Attempt.merged_into_id.is_(None), *conditions)
        .order_by(Attempt.created_at, Attempt.id)
    )

    return [
        AttemptSummary(
            attempt_id=attempt.id,
            planned_run_id=attempt.planned_run_id,
            plate_id=attempt.plate_id,
            contents=_contents(session, attempt.id),
            origin=AttemptOrigin(attempt.origin),
            state=(
                AttemptState.ENDED_UNKNOWN
                if attempt.owner_result == OwnerResult.PARTLY_GOOD
                or (attempt.waiting_because and attempt.state != AttemptState.RUNNING)
                else results.outcome_of(attempt)
            ),
            owner_result=OwnerResult(attempt.owner_result) if attempt.owner_result else None,
            outside_plan=attempt.outside_plan,
            simulated=attempt.simulated,
            started_at=attempt.started_at,
            ended_after=attempt.ended_after,
            ended_by=attempt.ended_by,
            usage_confirmed=attempt.usage_confirmed,
            contents_known=attempt.contents_known,
            recorded_at=attempt.created_at,
            used_spool_ids=_confirmed_hand_spools(attempt),
            start_grams=start_estimates.start_grams(attempt)
            if attempt.state == AttemptState.RUNNING
            else None,
        )
        for attempt in attempts
    ]


def _confirmed_hand_spools(attempt: Attempt) -> frozenset[UUID]:
    if attempt.origin != AttemptOrigin.MANUAL or not attempt.usage_confirmed:
        return frozenset()

    return frozenset(
        line.spool_id
        for line in as_usage(attempt.usage_lines)
        if line.spool_id is not None and line.grams != 0
    )


def planned_runs_of_prints(session: Session, attempt_ids: Collection[UUID]) -> dict[UUID, UUID]:
    """The planned run each visible print is linked to."""
    if not attempt_ids:
        return {}

    return {
        attempt_id: run_id
        for attempt_id, run_id in session.execute(
            select(Attempt.id, Attempt.planned_run_id).where(
                Attempt.id.in_(attempt_ids),
                Attempt.merged_into_id.is_(None),
                Attempt.removed_at.is_(None),
            )
        )
        if run_id is not None
    }


def print_answers(session: Session, attempt_ids: Collection[UUID]) -> dict[UUID, PrintAnswers]:
    """What is known about how these prints went. One that was merged since is left out."""
    attempts = session.scalars(
        select(Attempt).where(
            Attempt.id.in_(attempt_ids),
            Attempt.merged_into_id.is_(None),
            Attempt.removed_at.is_(None),
        )
    )

    return {
        attempt.id: PrintAnswers(
            attempt_id=attempt.id,
            name=attempt.label,
            is_running=attempt.state == AttemptState.RUNNING,
            started_at=filament_use.times_of(attempt).started_at,
            result_known=results.outcome_of(attempt)
            not in (AttemptState.RUNNING, AttemptState.ENDED_UNKNOWN),
            same_print_open=bool(same_print.open_questions(session, attempt)),
            usage_confirmed=attempt.usage_confirmed,
            simulated=attempt.simulated,
            status_is_fresh=_has_fresh_status(session, attempt),
        )
        for attempt in attempts
    }


def _has_fresh_status(session: Session, attempt: Attempt) -> bool:
    printer = session.get(Printer, attempt.printer_id) if attempt.printer_id else None

    if printer is None or attempt.observed_job_id is None:
        return False

    if not printer.configured or printer.paused:
        return False

    status = signals.read_signal(
        printer, "status", signals.printer_now(printer), get_printer_settings(), supported=True
    )

    return status.state is SignalState.FRESH


def last_ended_print(session: Session, *, simulated: bool) -> UUID | None:
    """The print that ended last, confirmed or not: its spools are the first to weigh."""
    return session.scalar(
        select(Attempt.id)
        .where(
            Attempt.state != AttemptState.RUNNING,
            Attempt.origin != AttemptOrigin.IMPORTED,
            Attempt.merged_into_id.is_(None),
            Attempt.removed_at.is_(None),
            Attempt.ended_by.is_not(None),
            Attempt.simulated.is_(simulated),
        )
        .order_by(Attempt.ended_by.desc(), Attempt.id.desc())
        .limit(1)
    )


def has_confirmed_print_since(session: Session, source: SourceState, since: datetime) -> bool:
    """Whether a print of this source started at or after the given time and was confirmed."""
    return (
        session.scalar(
            select(Attempt.id)
            .where(
                Attempt.started_at >= since,
                Attempt.ended_by.is_not(None),
                Attempt.usage_confirmed.is_(True),
                Attempt.origin != AttemptOrigin.IMPORTED,
                Attempt.merged_into_id.is_(None),
                Attempt.removed_at.is_(None),
                Attempt.simulated.is_(source.kind is SourceKind.DEMO),
                or_(Attempt.printer_id == source.printer_id, Attempt.printer_id.is_(None)),
            )
            .limit(1)
        )
        is not None
    )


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

    _record_expired_pause(session, printer, utc_now())

    if printer.paused == paused and (not paused or printer.paused_until == paused_until):
        return

    was_paused = printer.paused
    ended_at = printer.paused_until if printer.paused else None
    printer.paused = paused
    printer.paused_until = paused_until
    printer.retry_after = None
    printer.camera_retry_after = None
    printer.look_now_at = None
    printer.full_tries = 0

    if paused:
        alerting.close_outages(session, printer, signals.printer_now(printer))

    changes = {"paused": change(was_paused, paused)}

    if ended_at != paused_until:
        changes["paused_until"] = change(_moment(ended_at), _moment(paused_until))

    words = history_text.monitoring_changed(paused=paused, until=paused_until)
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


def record_expired_pauses(session: Session) -> None:
    now = utc_now()
    expired = session.scalars(
        select(Printer)
        .where(Printer.paused_by_owner.is_(True), Printer.paused_until <= now)
        .order_by(Printer.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()

    for printer in expired:
        _record_expired_pause(session, printer, now)


def _record_expired_pause(session: Session, printer: Printer, now: datetime) -> None:
    until = printer.paused_until

    if not printer.paused_by_owner or until is None or until > now:
        return

    printer.paused = False
    printer.paused_until = None

    followed = followed_by(session, is_demo=printer.simulated)
    if followed is None or followed.id != printer.id:
        return

    activity.record(
        session,
        ActivityEvent(
            actor=APP,
            action="printer.monitoring_resumed",
            target_type="printer",
            target_id=printer.id,
            target_label=printer.display_name,
            sentence=history_text.monitoring_changed(paused=False).sentence,
            occurred_at=until,
            changes={"paused": change(True, False), "paused_until": change(_moment(until), None)},
        ),
    )


def pause_end(length: PauseLength) -> datetime | None:
    """When a pause that begins now is over, on the real clock. None: when it is turned on."""
    now = utc_now()

    if length is PauseLength.UNTIL_ON:
        return None

    if length is PauseLength.HOUR:
        return now + timedelta(hours=1)

    tomorrow = now.astimezone(local_timezone()).date() + timedelta(days=1)

    return datetime.combine(tomorrow, _MORNING, local_timezone())


def _moment(at: datetime | None) -> str | None:
    return None if at is None else at.isoformat()


# --- Which printer the app follows ----------------------------------------------------------------


def source_state(session: Session) -> SourceState:
    """The printer source that is on, the printer itself and the time there.

    For the recorded demo that is the step it is at, so "the last 7 days" of a demo print are
    counted from the day of the recording.
    """
    kind = _SOURCE_KINDS[alerts.printer_source(session)]
    printer = followed_printer(session, kind)

    is_demo = kind is SourceKind.DEMO

    if printer is None:
        return SourceState(
            kind=kind,
            printer_id=None,
            now=utc_now(),
            channels=() if is_demo else OWN_CHANNELS,
            has_unreported_slots=is_demo,
        )

    reported = printer.signals.get("channels") or {}
    says_no_slots = reported.get("reported") == SignalState.UNSUPPORTED
    channels = {channel["channel"] for channel in reported.get("value") or ()}

    if not is_demo:
        # What it said before it had no slots any more is still stored.
        channels = {*OWN_CHANNELS, *(() if says_no_slots else channels)}

    return SourceState(
        kind=kind,
        printer_id=printer.id,
        now=signals.step_reached(printer),
        channels=tuple(sorted(channels)),
        has_unreported_slots=(
            is_demo
            and reported.get("value") is None
            and print_filaments.has_slots(printer)
            and not says_no_slots
        ),
    )


def reported_slots(session: Session) -> ReportedSlots:
    """What the followed printer last said about its slots, and what time it is for them."""
    return slots_reported.reported_slots(session, source_state(session))


def ensure_recorded_printer(session: Session) -> UUID | None:
    """The row of the recorded printer, made when the worker hasn't yet. None without a recording.

    For loading the sample data. Unlike a look of the worker it leaves every other printer as it is.
    """
    specs = registry.configured_printers(get_settings(), get_printer_settings())
    recorded = next((spec for spec in specs if spec.description.has_recording_clock), None)

    if recorded is None:
        return None

    description = recorded.description
    # What the settings say about it, as the worker stores it.
    values = {
        "provider": description.provider,
        "display_name": description.display_name,
        "simulated": description.simulated,
        "has_recording_clock": description.has_recording_clock,
        "verified_hardware": description.verified_hardware,
        "capabilities": description.model_dump(mode="json")["capabilities"],
        "configured": True,
    }

    return session.scalars(
        insert(Printer)
        .values(key=recorded.key, **values)
        .on_conflict_do_update(index_elements=[Printer.key], set_=values)
        .returning(Printer.id)
    ).one()


def followed_by(session: Session, *, is_demo: bool) -> Printer | None:
    """The printer that is on, for a print of this kind. None: it is of the other kind, or off."""
    kind = _SOURCE_KINDS[alerts.printer_source(session)]

    return followed_printer(session, kind) if (kind is SourceKind.DEMO) == is_demo else None


def followed_printer(session: Session, kind: SourceKind) -> Printer | None:
    """The configured printer of this source. The demo has two: the recording goes first."""
    if kind is SourceKind.OFF:
        return None

    return session.scalars(
        select(Printer)
        .where(Printer.configured.is_(True), Printer.simulated.is_(kind is SourceKind.DEMO))
        .order_by(Printer.has_recording_clock.desc(), Printer.key)
        .limit(1)
    ).first()
