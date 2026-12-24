"""What is in the slots of the recorded printer when the demo starts (D4, D10-data).

Slot 1 holds Black A, slot 2 White, slot 3 and the spool holder are empty. Nobody says what is in
slot 4, so it stays unknown.
"""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.settings import get_settings
from filamentry.demo.data import at

# The recorded printer normally gets its row from the worker. The demo can be loaded before the
# worker did that, and ``printer.service`` has no function for it yet.
from filamentry.printer import observer, registry
from filamentry.printer import service as printer
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import SourceKind
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotChange, SlotKind

# On the recording's clock: that morning, before "Two-tone label" starts.
_LOADED_SINCE = "2026-01-15 08:00"

# Kind of place, slot number and the code of its spool; None: empty.
_PLACES = (
    (SlotKind.FEEDER, 1, "B-04"),
    (SlotKind.FEEDER, 2, "W-02"),
    (SlotKind.FEEDER, 3, None),
    (SlotKind.EXTERNAL, None, None),
)


def fill_recorded_slots(session: Session) -> None:
    """Does nothing without the recorded demo, or when something was said about its slots before."""
    printer_id = _recorded_printer(session)

    if printer_id is None:
        return

    since = at(_LOADED_SINCE)

    # Loading the demo again must not overwrite what the owner changed since.
    if spools.slots_during(session, printer_id, since, None):
        return

    for kind, channel, code in _PLACES:
        spool_id = None

        if code is not None:
            spool = spools.find_by_code(session, code)

            # The owner used it up: then nobody knows what is in the slot.
            if spool is None or spool.retired:
                continue

            spool_id = spool.spool_id

        change = SlotChange(printer_id, kind, channel, spool_id, since)
        spools.assign_slot(session, OWNER, change, demo_at=since)


def _recorded_printer(session: Session) -> UUID | None:
    specs = registry.configured_printers(get_settings(), get_printer_settings())

    if not any(spec.description.has_recording_clock for spec in specs):
        return None

    found = printer.followed_printer(session, SourceKind.DEMO)

    if found is None or not found.has_recording_clock:
        observer.sync_printers(session, specs)
        found = printer.followed_printer(session, SourceKind.DEMO)

    return None if found is None else found.id
