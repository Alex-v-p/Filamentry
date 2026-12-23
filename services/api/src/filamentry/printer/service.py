"""Public functions of the printer module. Read-only towards the printer, always."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.printer.contracts import ActiveAttempt, CameraFrame


def latest_frame(session: Session, printer_id: UUID) -> CameraFrame | None:
    """The newest stored frame. Check ``captured_at``: it can be old."""
    raise NotImplementedError("B8")


def active_attempts(session: Session) -> list[ActiveAttempt]:
    """Attempts that were last seen running, on any printer."""
    raise NotImplementedError("B8")
