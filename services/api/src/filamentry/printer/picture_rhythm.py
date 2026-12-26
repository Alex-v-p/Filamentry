"""When the app fetches a camera picture: often while somebody looks, now and then while a print
runs that nobody looks at, and never while nothing prints (D6, "Freshness")."""

from datetime import datetime, timedelta
from enum import StrEnum

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from filamentry.printer import signals
from filamentry.printer.config import PrinterSettings
from filamentry.printer.contracts import AttemptState
from filamentry.printer.models import Attempt, Printer

# A page asks again every few seconds, and one note in between is enough.
_NOTED_EVERY = timedelta(seconds=3)


class CameraRest(StrEnum):
    """Why no picture is asked for now, although the camera works."""

    BETWEEN = "between"  # the next one is a moment away
    IDLE = "idle"  # nothing prints and nobody looks


def note_viewer(session: Session, printer: Printer) -> None:
    """Somebody has a page with the picture open. The page never waits for the worker."""
    now = signals.printer_now(printer)

    if printer.picture_wanted_at is not None and now - printer.picture_wanted_at < _NOTED_EVERY:
        return

    free = session.scalars(
        select(Printer).where(Printer.id == printer.id).with_for_update(skip_locked=True)
    ).first()

    if free is not None:
        free.picture_wanted_at = now


def rest_of(session: Session, printer: Printer, settings: PrinterSettings) -> CameraRest | None:
    """None: a picture is wanted now."""
    # Every moment of a recording has its own picture, and asking for it costs no printer anything.
    if printer.has_recording_clock:
        return None

    now = signals.printer_now(printer)
    looked_at = printer.picture_wanted_at

    if looked_at is not None and now - looked_at <= timedelta(seconds=settings.viewer_s):
        return None

    if not _prints(session, printer, now - timedelta(seconds=settings.picture_after_end_s)):
        return CameraRest.IDLE

    last_at = printer.camera_last_contact_at
    is_due = last_at is None or now - last_at >= timedelta(seconds=settings.unwatched_picture_s)

    return None if is_due else CameraRest.BETWEEN


def _prints(session: Session, printer: Printer, since: datetime) -> bool:
    """Whether a print runs, or ended only a moment ago."""
    found = session.scalar(
        select(Attempt.id)
        .where(
            Attempt.printer_id == printer.id,
            Attempt.observed_job_id.is_not(None),
            Attempt.merged_into_id.is_(None),
            or_(Attempt.state == AttemptState.RUNNING, Attempt.ended_by >= since),
        )
        .limit(1)
    )

    return found is not None
