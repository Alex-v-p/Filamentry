"""Public functions of the printer module. Read-only towards the printer, always."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.printer.contracts import ActiveAttempt, AttemptSummary, CameraFrame


def latest_frame(session: Session, printer_id: UUID) -> CameraFrame | None:
    """The newest stored frame. Check ``received_at``: it can be old."""
    raise NotImplementedError("B8")


def active_attempts(session: Session) -> list[ActiveAttempt]:
    """Attempts that were last seen running, on any printer."""
    raise NotImplementedError("B8")


def attempts_for_runs(session: Session, planned_run_ids: Sequence[UUID]) -> list[AttemptSummary]:
    """Every attempt linked to these planned runs, oldest first."""
    raise NotImplementedError("B8")
