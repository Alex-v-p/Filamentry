"""What time it is for a printer: the recording's clock for a replay, the real one otherwise.

Looks, camera pictures and print times are compared on this clock. How long something is stored,
and whether the detector itself was running, stay on the real clock.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.printer import service as printer
from filamentry.printer.contracts import ActiveAttempt

# Stopgap: the printer module has this function, but its service does not offer it yet.
from filamentry.printer.signals import printer_now


def now_at(session: Session, printer_id: UUID) -> datetime:
    return printer_now(printer.get_printer(session, printer_id))


def look_time(session: Session, attempt: ActiveAttempt) -> datetime:
    """When a look at this print takes place.

    A recording only moves on when the worker reads its next step. While the worker is down, "now"
    runs ahead of it and jumps back later, so its looks count up to the last step that was read.
    """
    recorded_at = printer.get_printer(session, attempt.printer_id).clock_at

    if attempt.simulated and recorded_at is not None:
        return recorded_at

    return now_at(session, attempt.printer_id)
