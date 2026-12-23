"""What time it is for a printer: the recording's clock for a replay, the real one otherwise.

Looks, camera pictures and print times are compared on this clock. How long something is stored,
and whether the detector itself was running, stay on the real clock.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.printer import service as printer

# Stopgap: the printer module has this function, but its service does not offer it yet.
from filamentry.printer.signals import printer_now


def now_at(session: Session, printer_id: UUID) -> datetime:
    return printer_now(printer.get_printer(session, printer_id))
