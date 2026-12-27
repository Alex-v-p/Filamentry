"""The side column of the inbox: what is watched now (D7, C12 and C39.3)."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.ai import service as ai
from filamentry.ai.contracts import AiState, Feature
from filamentry.ai.schemas_detection import DetectionBlock
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertKind, PrinterSource
from filamentry.inbox.schemas import (
    MutedKind,
    Watched,
    WatchedCamera,
    WatchedDetection,
    WatchedPrinter,
)
from filamentry.printer import alerting, header_status
from filamentry.printer import service as printer
from filamentry.printer.alerting import PrinterInAlert


def watched(session: Session) -> Watched:
    source = printer.source_state(session)
    known = (
        None if source.printer_id is None else alerting.printer_in_alert(session, source.printer_id)
    )

    return Watched(
        printer=_printer(session),
        camera=None
        if known is None
        else WatchedCamera(
            has_camera=known.has_camera,
            last_picture_at=known.last_picture_at,
            is_fresh=known.is_picture_fresh,
        ),
        detection=_detection(session, source.printer_id, known),
        kinds=len(AlertKind),
        muted=[
            MutedKind(kind=one.kind, until=one.until, until_attempt_id=one.until_attempt_id)
            for one in alerts.muted_until(session)
        ],
    )


def _printer(session: Session) -> WatchedPrinter | None:
    header = header_status.current(session)

    if header is None:
        return None

    if header.watching_paused:
        return WatchedPrinter(
            state="watching_paused", since=None, paused_until=header.watching_paused_until
        )

    if header.is_outdated:
        return WatchedPrinter(
            state="status_unknown", since=header.last_status_at, paused_until=None
        )

    return WatchedPrinter(state=header.state, since=header.last_status_at, paused_until=None)


def _detection(
    session: Session, printer_id: UUID | None, known: PrinterInAlert | None
) -> WatchedDetection:
    """ASSUMPTION(detection-switch): the switch per source comes with slice detection-api. Until
    then the one switch of AI counts, also for the recording."""
    source = alerts.printer_source()
    blocked_by = _blocked_by(session, source, known)
    is_on = ai.feature_is_on(ai.controls(session), Feature.DETECTION)

    return WatchedDetection(
        is_on=is_on and blocked_by is None,
        blocked_by=blocked_by,
        attempt_id=_print_it_is_about(session, source, printer_id),
    )


def _blocked_by(
    session: Session, source: PrinterSource, known: PrinterInAlert | None
) -> DetectionBlock | None:
    if source is PrinterSource.OFF:
        return DetectionBlock.NO_PRINTER

    if known is not None and not known.has_camera:
        return DetectionBlock.NO_CAMERA

    # The findings of the recording come with it, so it needs no AI.
    if source is PrinterSource.DEMO:
        return None

    status = ai.status(session)

    if status.state is AiState.SWITCHED_OFF:
        return DetectionBlock.AI_OFF

    if status.state is AiState.NOT_CONFIGURED:
        return DetectionBlock.NOT_SET_UP

    return None if status.vision_model else DetectionBlock.NO_PICTURE_MODEL


def _print_it_is_about(
    session: Session, source: PrinterSource, printer_id: UUID | None
) -> UUID | None:
    """The one that runs now, else the last one that ended."""
    running = [
        attempt.attempt_id
        for attempt in printer.active_attempts(session)
        if attempt.printer_id == printer_id
    ]

    if running:
        return running[-1]

    if source is PrinterSource.OFF:
        return None

    return printer.last_ended_print(session, simulated=source is PrinterSource.DEMO)
