"""Which printer the app follows, and what time it is there.

Every alert is judged by the clock of its source: the recording's own for a demo alert, the real
one otherwise. Nobody is asked: the printer module reports each look it takes.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import UUID

from sqlalchemy import ColumnElement, SQLColumnExpression, exists, select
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
        # The recording stands still between two looks, so its time is not extrapolated. The demo
        # also has a printer without a recording, which says nothing about this time.
        recording = session.scalars(
            select(PrinterLook.recorded_at)
            .where(PrinterLook.recorded_at.is_not(None))
            .order_by(PrinterLook.looked_at.desc())
            .limit(1)
        ).one_or_none()

    return Clocks(real=utc_now(), recording=recording)


def is_on_real_clock(printer_id: SQLColumnExpression[UUID | None]) -> ColumnElement[bool]:
    """Whether this printer was looked at and has no recording. For use in a query."""
    return exists().where(PrinterLook.printer_id == printer_id, PrinterLook.recorded_at.is_(None))


def note_look(
    session: Session,
    printer_id: UUID,
    *,
    recorded_at: datetime | None,
    next_look_after_s: float,
) -> datetime | None:
    """Remembers a look at a printer, good or not. Returns when this look was planned."""
    now = utc_now()
    look = session.get(PrinterLook, printer_id)

    if look is None:
        session.add(
            PrinterLook(
                printer_id=printer_id,
                recorded_at=recorded_at,
                looked_at=now,
                next_look_after_s=next_look_after_s,
            )
        )
        session.flush()

        return None

    planned_at = look.looked_at + timedelta(seconds=look.next_look_after_s)
    look.recorded_at = recorded_at
    look.looked_at = now
    look.next_look_after_s = next_look_after_s
    session.flush()

    return planned_at
