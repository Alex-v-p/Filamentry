"""Which printer the app follows, and what time it is there.

Every alert is judged by the clock of its source: the recording's own for a demo alert, the real
one otherwise. Nobody is asked: the printer module reports each look it takes.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import ColumnElement, SQLColumnExpression, exists, select
from sqlalchemy.orm import Session

from filamentry.alerts.contracts import PrinterSource
from filamentry.alerts.models import Incident, PrinterLook
from filamentry.core.clock import utc_now
from filamentry.core.demo_port import demo_now
from filamentry.core.settings import get_settings


def printer_source(session: Session) -> PrinterSource:
    """The one place that says which source is on.

    ASSUMPTION(printer-source): derived from the configured provider until the source is a
    setting of its own. With both configured the owner's printer counts: demo alerts must never
    pass for real ones. The recording ends when the demo data is removed.
    """
    settings = get_settings()

    if settings.cc2_enabled:
        return PrinterSource.CC2

    has_recording = settings.replay_url and demo_now(session).may_play_recording

    return PrinterSource.DEMO if has_recording else PrinterSource.OFF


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

    if printer_source(session) is PrinterSource.DEMO:
        # The recording stands still between two looks, so its time is not extrapolated. The demo
        # also has a printer without a recording, which says nothing about this time.
        recording = session.scalars(
            select(PrinterLook.recorded_at)
            .where(PrinterLook.recorded_at.is_not(None))
            .order_by(PrinterLook.looked_at.desc())
            .limit(1)
        ).one_or_none()

    return Clocks(real=utc_now(), recording=recording)


def moment_for(session: Session, incident: Incident) -> datetime:
    """ "Now" for this alert, on the clock of the printer that it is about.

    A demo alert is on the recording's clock, whichever source is on now. It never gives a moment
    before the alert was last seen: the recording can have started again since.
    """
    look = session.get(PrinterLook, incident.printer_id) if incident.printer_id else None

    if not incident.simulated or look is None or look.recorded_at is None:
        return utc_now()

    return max(look.recorded_at, incident.last_observed_at)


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
