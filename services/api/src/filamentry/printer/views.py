"""Builds the responses from stored state. The API never talks to a printer."""

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.quick_contracts import UndoRef
from filamentry.core.signals import Reading, SignalState
from filamentry.library import service as library
from filamentry.library.contracts import RevisionRef
from filamentry.printer import (
    form_facts,
    form_lines,
    matching,
    pieces,
    print_entries,
    print_list,
    results,
    same_print,
    service,
    signals,
    tracking,
)
from filamentry.printer.config import PrinterSettings, get_printer_settings
from filamentry.printer.contents import contents_of
from filamentry.printer.contracts import (
    AttemptOrigin,
    AttemptState,
    Capability,
    CapabilitySupport,
    PrinterStatus,
)
from filamentry.printer.models import Attempt, AttemptContentRow, Printer, UndoStep
from filamentry.printer.schemas import (
    AttemptView,
    CameraView,
    ConnectionView,
    ContentView,
    LastKnown,
    MatchView,
    PrinterView,
    SuggestedLineView,
    UsageLineView,
)
from filamentry.printer.undo_steps import UndoKind, current_step

_SIGNAL_CAPABILITIES = {
    "status": Capability.TELEMETRY,
    "progress": Capability.PROGRESS,
    "remaining": Capability.ETA,
    "nozzle": Capability.TEMPERATURES,
    "bed": Capability.TEMPERATURES,
    "channels": Capability.CHANNELS,
}


def _supports(printer: Printer, capability: Capability) -> bool:
    return printer.capabilities.get(capability) != CapabilitySupport.UNSUPPORTED


def camera_view(
    session: Session, printer: Printer, now: datetime, settings: PrinterSettings
) -> CameraView:
    if not _supports(printer, Capability.CAMERA):
        return CameraView(
            state=SignalState.UNSUPPORTED,
            received_at=None,
            age_s=None,
            frozen=False,
            has_frame=False,
        )

    frame = service.latest_frame(session, printer.id)

    if frame is None:
        state = SignalState.UNAVAILABLE if printer.camera_missing else SignalState.UNKNOWN
        return CameraView(state=state, received_at=None, age_s=None, frozen=False, has_frame=False)

    frozen = (
        printer.frame_key == frame.frame_key
        and printer.frame_key_since is not None
        and frame.received_at - printer.frame_key_since
        >= timedelta(seconds=settings.frozen_after_s)
    )
    state = signals.age_state(
        frame.received_at, now, settings.camera_stale_s, settings.camera_unavailable_s
    )

    if state is SignalState.FRESH and (frozen or printer.camera_missing):
        state = SignalState.STALE

    return CameraView(
        state=state,
        received_at=frame.received_at,
        age_s=max(int((now - frame.received_at).total_seconds()), 0),
        frozen=frozen,
        has_frame=state is not SignalState.UNAVAILABLE,
    )


def _last_known(printer: Printer, status: Reading[Any], now: datetime) -> LastKnown | None:
    """Kept apart from the current status, for when that is no longer fresh."""
    entry = printer.signals.get("status")

    if status.state is SignalState.FRESH or not entry or entry["value"] is None:
        return None

    observed_at = datetime.fromisoformat(entry["observed_at"])
    job = (printer.signals.get("job") or {}).get("value")

    return LastKnown(
        status=PrinterStatus(entry["value"]),
        job_label=job["label"] if job else None,
        observed_at=observed_at,
        age_s=max(int((now - observed_at).total_seconds()), 0),
    )


def printer_view(session: Session, printer: Printer) -> PrinterView:
    settings = get_printer_settings()
    now = signals.printer_now(printer)
    readings = {
        name: signals.read_signal(
            printer, name, now, settings, supported=_supports(printer, capability)
        )
        for name, capability in _SIGNAL_CAPABILITIES.items()
    }
    camera = camera_view(session, printer, now, settings)
    missing = {
        _SIGNAL_CAPABILITIES[name]
        for name, reading in readings.items()
        if reading.state is SignalState.UNAVAILABLE
    }

    if camera.state is SignalState.UNAVAILABLE:
        missing.add(Capability.CAMERA)

    capabilities = {
        Capability(name): CapabilitySupport.TEMPORARILY_MISSING
        if Capability(name) in missing
        else CapabilitySupport(support)
        for name, support in printer.capabilities.items()
    }
    status = readings["status"]
    remaining = readings["remaining"]
    job = (printer.signals.get("job") or {}).get("value")

    attempt = tracking.open_attempt(session, printer.id)

    return PrinterView(
        id=printer.id,
        display_name=printer.display_name,
        provider=printer.provider,
        simulated=printer.simulated,
        is_demo=printer.simulated,
        verified_hardware=printer.verified_hardware,
        configured=printer.configured,
        monitoring_paused=printer.paused,
        now=now,
        capabilities=capabilities,
        status=status.model_dump(),
        job_label=job["label"] if job and status.value is not None else None,
        progress_pct=readings["progress"].model_dump(),
        remaining_s=remaining.model_dump(),
        printer_eta_at=signals.fresh_finish_at(remaining),
        nozzle_c=readings["nozzle"].model_dump(),
        bed_c=readings["bed"].model_dump(),
        channels=readings["channels"].model_dump(),
        camera=camera,
        last_known=_last_known(printer, status, now),
        connection=ConnectionView(
            last_contact_at=printer.last_contact_at,
            last_success_at=printer.last_success_at,
            last_error=printer.last_error,
            last_error_at=printer.last_error_at,
            reconnect_count=printer.reconnect_count,
            diagnostics=printer.diagnostics,
        ),
        active_attempt_id=attempt.id if attempt else None,
    )


def _model_id(
    contents: Sequence[AttemptContentRow],
    revisions: Mapping[UUID, RevisionRef],
    attempt: Attempt,
    models_of_plates: Mapping[UUID, tuple[UUID, str]],
) -> UUID | None:
    """By what was on the plate; without any part that is known, by the plate."""
    for row in contents:
        if ref := revisions.get(row.revision_id):
            return ref.model_id

    if contents:
        return None
    if attempt.plate_id is None:
        return attempt.logged_model_id

    return models_of_plates.get(attempt.plate_id, (None, None))[0]


def attempt_view(session: Session, attempt: Attempt, undo_id: UUID | None = None) -> AttemptView:
    """The typed reference belongs to the print. Only a new action has an undo_id receipt."""
    [view] = attempt_views(session, [attempt])
    step = session.get(UndoStep, undo_id) if undo_id else current_step(session, attempt)
    view.undo_id = undo_id
    if step and not step.undone_at:
        kind = UndoKind(step.kind)
        view.undo = UndoRef(kind="batch" if kind is UndoKind.ACCEPTED else "printer", id=step.id)
        view.event_id = step.event_id

    return view


def attempt_views(session: Session, rows: list[Attempt]) -> list[AttemptView]:
    contents = {attempt.id: contents_of(session, attempt.id) for attempt in rows}
    revision_ids: list[UUID] = [row.revision_id for items in contents.values() for row in items]
    revisions = library.revision_refs(session, revision_ids) if revision_ids else {}
    plate_ids = [row.plate_id for row in rows if row.plate_id is not None and not contents[row.id]]
    models_of_plates = print_list.model_names_of(session, plate_ids)
    views = []

    for attempt in rows:
        match = matching.active_match(session, attempt.id)
        open_usage = (
            attempt.origin != AttemptOrigin.IMPORTED
            and attempt.state != AttemptState.RUNNING
            and not attempt.settlement_complete
        )
        end_seen = attempt.ended_by is not None and attempt.ended_after == attempt.ended_by
        content_views = []

        for row in contents[attempt.id]:
            ref = revisions.get(row.revision_id)
            good, failed = pieces.proposed_copies(attempt.state, row.copies)
            content_views.append(
                ContentView(
                    revision_id=row.revision_id,
                    model_name=ref.model_name if ref else None,
                    part_name=ref.part_name if ref else None,
                    revision_label=ref.revision_label if ref else None,
                    copies=row.copies,
                    good=row.good,
                    failed=row.failed,
                    fit=row.fit,
                    proposed_good=good,
                    proposed_failed=failed,
                )
            )

        views.append(
            AttemptView(
                id=attempt.id,
                version=attempt.version,
                printer_id=attempt.printer_id,
                origin=attempt.origin,
                state=attempt.state,
                end=results.end_of(session, attempt),
                owner_result=attempt.owner_result,
                confirmed_at=attempt.confirmed_at,
                waiting_because=attempt.waiting_because,
                label=attempt.label,
                simulated=attempt.simulated,
                is_demo=attempt.simulated,
                plate_id=attempt.plate_id,
                model_id=_model_id(contents[attempt.id], revisions, attempt, models_of_plates),
                planned_run_id=attempt.planned_run_id,
                outside_plan=attempt.outside_plan and attempt.planned_run_id is None,
                started_at=attempt.started_at,
                ended_after=None if end_seen else attempt.ended_after,
                ended_by=form_facts.end_view(attempt).ended_by,
                end_seen=end_seen,
                elapsed_s=attempt.elapsed_s,
                joined_late=attempt.joined_late,
                possible_duplicate=attempt.possible_duplicate,
                notes=attempt.notes,
                has_photo=attempt.photo_file_id is not None,
                match=MatchView(
                    plate_id=match.plate_id,
                    method=match.method,
                    confirmed_by=match.confirmed_by,
                    evidence=match.evidence,
                )
                if match
                else None,
                contents=content_views,
                contents_known=attempt.contents_known,
                usage_confirmed=attempt.usage_confirmed,
                settlement_complete=attempt.settlement_complete,
                settlement_number=attempt.settlement_number,
                usage_lines=[
                    UsageLineView.model_validate(line)
                    for line in print_entries.editable(attempt.usage_lines)
                ],
                history_grams=attempt.history_grams,
                suggested_lines=[
                    SuggestedLineView.model_validate(line)
                    for line in form_lines.suggestion(session, attempt)
                ]
                if open_usage
                else [],
                merge_candidates=same_print.merge_candidates(session, attempt),
                removed_at=attempt.removed_at,
                form_is_folded=attempt.form_folded_at is not None,
            )
        )

    return views
