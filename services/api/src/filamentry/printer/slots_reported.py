"""What the followed printer says about its slots, for the screens about filament."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.signals import SignalState
from filamentry.printer import signals
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import ReportedSlot, ReportedSlots, SourceState
from filamentry.printer.models import Printer


def reported_slots(session: Session, source: SourceState) -> ReportedSlots:
    """``source`` is the printer that is followed. Without one the slots are empty."""
    printer = None if source.printer_id is None else session.get(Printer, source.printer_id)

    if printer is None:
        return ReportedSlots(source, changes_now=source.now)

    stored = printer.signals.get("channels") or {}
    observed_at = stored.get("observed_at")
    channels = signals.read_signal(
        printer, "channels", signals.printer_now(printer), get_printer_settings(), supported=True
    )

    return ReportedSlots(
        source=source,
        changes_now=signals.furthest_reached(printer),
        slots=tuple(
            ReportedSlot(one["channel"], one.get("colour_name"), bool(one.get("active")))
            for one in stored.get("value") or ()
        ),
        observed_at=None if observed_at is None else datetime.fromisoformat(observed_at),
        is_fresh=channels.state is SignalState.FRESH and not printer.paused,
    )


def demo_moment(session: Session) -> datetime | None:
    """The furthest moment the recorded demo ever reached, also when it isn't followed now.

    The place of a weighing in the history of a sample spool. None: it was never looked at.
    """
    printer = session.scalars(
        select(Printer)
        .where(Printer.has_recording_clock.is_(True), Printer.last_observed_at.is_not(None))
        .order_by(Printer.last_observed_at.desc())
        .limit(1)
    ).first()

    return None if printer is None else signals.furthest_reached(printer)
