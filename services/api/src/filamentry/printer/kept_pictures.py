"""The last camera picture of each print, kept as long as the print.

It has its own folder, so clearing the cache never reaches it. Until 10 minutes after the end a
newer picture takes its place: that is written beside the old one, and the old one goes once the
new one is saved. So a print always has one that can be read.
"""

import logging
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from uuid import UUID

from sqlalchemy import event, or_, select, update
from sqlalchemy.orm import Session

from filamentry.core.ids import new_id
from filamentry.core.settings import get_settings
from filamentry.printer import frames
from filamentry.printer.config import PrinterSettings
from filamentry.printer.contracts import AttemptState, CameraFrame
from filamentry.printer.models import Attempt, Printer

logger = logging.getLogger(__name__)


class _Trouble:
    """A disk that keeps failing is named once, not with every picture."""

    is_known = False


_trouble = _Trouble()


@dataclass(frozen=True)
class KeptPicture:
    data: bytes
    media_type: str


def _folder(attempt_id: UUID) -> Path:
    return get_settings().pictures_dir / "prints" / str(attempt_id)


def keep(session: Session, printer: Printer, frame: CameraFrame, settings: PrinterSettings) -> None:
    """Call it for every good live picture. It changes nothing for an older one."""
    attempt_id = _print_of(session, printer, frame, settings)

    if attempt_id is None:
        return

    name = str(new_id())

    try:
        frames.write_atomically(_folder(attempt_id) / name, frame.data)
    except OSError as failure:
        # A full or missing disk costs the picture, never the status of the print.
        if not _trouble.is_known:
            logger.error("Camera pictures can't be kept (%s)", type(failure).__name__)

        _trouble.is_known = True
        return

    _trouble.is_known = False
    # Without the version: an open form about this print must not fail for a new picture.
    session.execute(
        update(Attempt)
        .where(Attempt.id == attempt_id)
        .values(
            kept_picture_name=name,
            kept_picture_media_type=frame.media_type,
            kept_picture_at=frame.received_at,
            updated_at=Attempt.updated_at,
        )
        .execution_options(synchronize_session=False)
    )
    event.listen(session, "after_commit", lambda _: _remove_others(attempt_id, name), once=True)


def _print_of(
    session: Session, printer: Printer, frame: CameraFrame, settings: PrinterSettings
) -> UUID | None:
    """The print that this picture shows: the newest one that had begun by then. None when that
    ended too long before it, or already has a newer picture."""
    since = frame.received_at - timedelta(seconds=settings.picture_after_end_s)
    newest = (
        select(Attempt.id)
        .where(
            Attempt.printer_id == printer.id,
            Attempt.observed_job_id.is_not(None),
            Attempt.merged_into_id.is_(None),
            Attempt.started_at <= frame.received_at,
        )
        .order_by(Attempt.started_at.desc(), Attempt.id.desc())
        .limit(1)
        .scalar_subquery()
    )

    return session.scalar(
        select(Attempt.id)
        .where(
            Attempt.id == newest,
            or_(Attempt.state == AttemptState.RUNNING, Attempt.ended_by >= since),
            or_(Attempt.kept_picture_at.is_(None), Attempt.kept_picture_at < frame.received_at),
        )
        # The owner may be saving this print right now. The next picture comes soon.
        .with_for_update(skip_locked=True)
    )


def _remove_others(attempt_id: UUID, name: str) -> None:
    try:
        for path in _folder(attempt_id).iterdir():
            if path.name != name:
                path.unlink(missing_ok=True)
    except OSError as failure:
        logger.error("An old camera picture could not be removed (%s)", type(failure).__name__)


def picture_of(attempt: Attempt) -> KeptPicture | None:
    if attempt.kept_picture_name is None or attempt.kept_picture_media_type is None:
        return None

    try:
        data = (_folder(attempt.id) / attempt.kept_picture_name).read_bytes()
    except OSError:
        return None

    return KeptPicture(data, attempt.kept_picture_media_type)
