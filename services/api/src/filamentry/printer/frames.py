"""Camera pictures in the cache volume: the newest one and a short buffer of distinct ones."""

import contextlib
from datetime import datetime
from pathlib import Path
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.core.ids import new_id
from filamentry.core.settings import get_settings
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import CameraFrame
from filamentry.printer.models import Frame, Printer

SVG = "image/svg+xml"

_SVG_POLICY = "sandbox; default-src 'none'; style-src 'unsafe-inline'"

_SIGNATURES = {
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/webp": (b"RIFF",),
}


def is_allowed_image(media_type: str, data: bytes, *, simulated: bool) -> bool:
    """SVG can carry script, so only the simulated provider may send it."""
    if media_type == SVG:
        return simulated and data.lstrip().startswith((b"<svg", b"<?xml"))

    signatures = _SIGNATURES.get(media_type)

    if signatures is None or not data.startswith(signatures):
        return False

    return media_type != "image/webp" or data[8:12] == b"WEBP"


def safe_headers(media_type: str | None, cache_control: str) -> dict[str, str]:
    """For serving a picture. It can be opened directly: an SVG must never run as part of the
    app."""
    headers = {"Cache-Control": cache_control, "X-Content-Type-Options": "nosniff"}

    if media_type == SVG:
        headers["Content-Security-Policy"] = _SVG_POLICY

    return headers


def _folder(printer_id: UUID) -> Path:
    return get_settings().cache_dir / "camera" / str(printer_id)


def write_atomically(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_bytes(data)
    temporary.replace(path)


def _newest(session: Session, printer_id: UUID, limit: int) -> list[Frame]:
    return list(
        session.scalars(
            select(Frame)
            .where(Frame.printer_id == printer_id)
            .order_by(Frame.received_at.desc(), Frame.id.desc())
            .limit(limit)
        )
    )


def last_received_at(session: Session, printer_id: UUID) -> datetime | None:
    return session.scalar(select(func.max(Frame.received_at)).where(Frame.printer_id == printer_id))


def store(session: Session, printer: Printer, frame: CameraFrame) -> None:
    """Keeps a new picture. The same picture again only moves its receipt time forward."""
    latest = next(iter(_newest(session, printer.id, 1)), None)

    # A late or replayed picture never replaces a newer one.
    if latest is not None and frame.received_at < latest.received_at:
        return

    if latest is not None and latest.frame_key == frame.frame_key:
        latest.received_at = frame.received_at
        kept = _folder(printer.id) / latest.file_name

        # The cache volume may have been cleared since.
        if not kept.exists():
            write_atomically(kept, frame.data)

        return

    file_name = str(new_id())
    write_atomically(_folder(printer.id) / file_name, frame.data)
    session.add(
        Frame(
            printer_id=printer.id,
            frame_key=frame.frame_key,
            received_at=frame.received_at,
            device_time=frame.device_time,
            media_type=frame.media_type,
            file_name=file_name,
            simulated=frame.simulated,
        )
    )
    printer.frame_key = frame.frame_key
    printer.frame_key_since = frame.received_at
    session.flush()
    _prune(session, printer.id)


def _prune(session: Session, printer_id: UUID) -> None:
    kept = _newest(session, printer_id, get_printer_settings().evidence_frames)
    kept_names = {row.file_name for row in kept}

    for row in session.scalars(
        select(Frame).where(
            Frame.printer_id == printer_id, Frame.id.not_in([item.id for item in kept])
        )
    ):
        session.delete(row)

    # Also removes files left behind by a transaction that rolled back.
    for path in _folder(printer_id).iterdir():
        if path.name not in kept_names:
            with contextlib.suppress(FileNotFoundError):
                path.unlink()


def _load(row: Frame) -> CameraFrame | None:
    try:
        data = (_folder(row.printer_id) / row.file_name).read_bytes()
    except FileNotFoundError:
        # The cache volume can be cleared at any time.
        return None

    return CameraFrame(
        received_at=row.received_at,
        device_time=row.device_time,
        media_type=row.media_type,
        data=data,
        frame_key=row.frame_key,
        simulated=row.simulated,
    )


def newest_frames(session: Session, printer_id: UUID, limit: int) -> list[CameraFrame]:
    """Oldest first."""
    loaded = [_load(row) for row in _newest(session, printer_id, limit)]

    return [frame for frame in reversed(loaded) if frame is not None]
