"""Which printer the app follows, and what time it is there.

Every alert is judged by the clock of its source: the recording's own for a demo alert, the real
one otherwise. Nobody is asked: the printer module reports each look it takes.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.alerts.models import PrinterLook
from filamentry.core.clock import utc_now
from filamentry.core.settings import get_settings


class PrinterSource(StrEnum):
    OWN = "own"
    RECORDING = "recording"
    OFF = "off"


def printer_source() -> PrinterSource:
    """The one place that says which source is on.

    ASSUMPTION(printer-source): derived from the configured provider until the source is a
    setting of its own. With both configured the owner's printer counts: demo alerts must never
    pass for real ones.
    """
    settings = get_settings()

    if settings.cc2_enabled:
        return PrinterSource.OWN

    return PrinterSource.RECORDING if settings.replay_url else PrinterSource.OFF


@dataclass(frozen=True)
class Clocks:
    real: datetime
    # Empty while another source is on, or before the first look at the recording.
    recording: datetime | None

    @property
    def source(self) -> datetime:
        """The time at the printer the app follows now."""
        return self.recording or self.real


def clocks(session: Session) -> Clocks:
    recording = None

    if printer_source() is PrinterSource.RECORDING:
        # The recording stands still between two looks, so its time is not extrapolated.
        recording = session.scalars(
            select(PrinterLook.printer_time)
            .where(PrinterLook.simulated)
            .order_by(PrinterLook.looked_at.desc())
            .limit(1)
        ).one_or_none()

    return Clocks(real=utc_now(), recording=recording)


def note_look(
    session: Session, printer_id: UUID, *, simulated: bool, printer_time: datetime
) -> datetime | None:
    """Remembers a look at a printer, good or not. Returns the server's time of the one before."""
    now = utc_now()
    look = session.get(PrinterLook, printer_id)

    if look is None:
        session.add(
            PrinterLook(
                printer_id=printer_id,
                simulated=simulated,
                printer_time=printer_time,
                looked_at=now,
            )
        )
        session.flush()

        return None

    previous = look.looked_at
    look.simulated = simulated
    look.printer_time = printer_time
    look.looked_at = now
    session.flush()

    return previous
