"""What is in the slots of the recorded printer when the demo starts (D4, D10-data).

Slot 1 holds Black A, slot 2 White, slot 3 and the spool holder are empty. Nobody says what is in
slot 4, so it stays unknown.
"""

from contextlib import suppress

from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.demo.data import at
from filamentry.demo.spool_data import SPOOLS, spool_id_of
from filamentry.printer import service as printer
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotChange, SlotKind, SpoolStock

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
    printer_id = printer.ensure_recorded_printer(session)

    if printer_id is None:
        return

    since = at(_LOADED_SINCE)

    # Loading the demo again must not overwrite what the owner changed since.
    if spools.slots_during(session, printer_id, since, None):
        return

    for kind, channel, code in _PLACES:
        spool_id = None

        if code is not None:
            spool = _sample_spool(session, code)

            # The owner used it up: then nobody knows what is in the slot.
            if spool is None or spool.retired:
                continue

            spool_id = spool.spool_id

        change = SlotChange(printer_id, kind, channel, spool_id, since)

        # Refused, before anything is written, when the owner has put the spool elsewhere since.
        with suppress(ConflictError):
            spools.assign_slot(session, OWNER, change, demo_at=since)


def _sample_spool(session: Session, code: str) -> SpoolStock | None:
    """By its ID: with this code it can be a spool of the owner, and the sample got another one."""
    [data] = [one for one in SPOOLS if one.code == code]

    return next(iter(spools.list_stock(session, [spool_id_of(data)])), None)
