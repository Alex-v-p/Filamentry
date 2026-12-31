"""The side column of the inbox: what is watched now (D7, C12 and C39.3)."""

from uuid import UUID

from sqlalchemy.orm import Session

# The door of camera detection: it builds on ``ai.service``, so it can't stand in there.
from filamentry.ai import detection_settings
from filamentry.ai.contracts import DetectionSource
from filamentry.ai.schemas_detection import DetectionBlock
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertKind
from filamentry.inbox.schemas import (
    MutedKind,
    Watched,
    WatchedCamera,
    WatchedDetection,
    WatchedPrinter,
)
from filamentry.printer import header_status
from filamentry.printer import service as printer
from filamentry.printer.contracts import SourceState


def watched(session: Session) -> Watched:
    source = printer.source_state(session)
    known = (
        None if source.printer_id is None else printer.printer_in_alert(session, source.printer_id)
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
        detection=_detection(session, source),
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


def _detection(session: Session, followed: SourceState) -> WatchedDetection:
    """Each source has a switch of its own; the findings of the recording need no AI."""
    source = detection_settings.followed_source(followed)

    if source is None:
        return WatchedDetection(is_on=False, blocked_by=DetectionBlock.NO_PRINTER, attempt_id=None)

    blocked_by = detection_settings.blocked_by(session, source)

    return WatchedDetection(
        is_on=detection_settings.switch(session, source).is_on and blocked_by is None,
        blocked_by=blocked_by,
        attempt_id=_print_it_is_about(session, source, followed.printer_id),
    )


def _print_it_is_about(
    session: Session, source: DetectionSource, printer_id: UUID | None
) -> UUID | None:
    """The one that runs now, else the last one that ended."""
    running = [
        attempt.attempt_id
        for attempt in printer.active_attempts(session)
        if attempt.printer_id == printer_id
    ]

    if running:
        return running[-1]

    return printer.last_ended_print(session, simulated=source is DetectionSource.DEMO)
