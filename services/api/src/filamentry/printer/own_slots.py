"""Which set of slots a print or a source uses (D4, "Your own slots").

The source "Off" and the own printer share the owner's slots, so nothing that the owner set changes
when a printer is connected, lost or turned off. Only the recorded demo has slots of its own.
"""

from uuid import UUID

from filamentry.spools.contracts import OWN_SLOTS

# The slots of the Centauri Carbon 2, the only printer that the app knows. They are always there,
# also without a printer, and whatever it reports.
OWN_CHANNELS = (1, 2, 3, 4)

# Of a recorded demo that was never looked at: nothing can be set there yet.
_NOT_THERE_YET = UUID(int=1)


def slots_id(printer_id: UUID | None, *, simulated: bool) -> UUID:
    """The ID under which ``spools`` keeps the slots. Never the ID of an own printer."""
    if not simulated:
        return OWN_SLOTS

    return printer_id or _NOT_THERE_YET
