"""What time it is for a printer: the recording's clock for a replay, the real one otherwise.

Looks, camera pictures and print times are compared on this clock. How long something is stored,
and whether the detector itself was running, stay on the real clock.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.printer import service as printer
from filamentry.printer.contracts import ActiveAttempt


def now_at(session: Session, printer_id: UUID) -> datetime:
    return printer.present_moment(session, printer_id)


def step_time(session: Session, printer_id: UUID) -> datetime:
    """The time up to which looks are counted.

    A recording only moves on when the worker reads its next step. While the worker is down, "now"
    runs ahead of it and jumps back later, so its looks count up to the step the recording is at.
    """
    return printer.current_step_moment(session, printer_id)


def look_time(session: Session, attempt: ActiveAttempt) -> datetime:
    """When a look at this print takes place."""
    return step_time(session, attempt.printer_id)
