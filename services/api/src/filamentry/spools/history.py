"""What this module's history entries share: the values an undo depends on, and earlier entries."""

from collections.abc import Iterable
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    ActivityEntry,
    ActivityFilter,
    UndoAvailability,
    UndoRule,
)
from filamentry.spools.contracts import SETTLEMENT_NUMBER_FACT, SlotKind
from filamentry.spools.models import WeighIn

# --- Why an entry can no longer be undone ---------------------------------------------------------

# A newer weighing, rough amount or corrected amount of the spool stands in the way.
NEWER_AMOUNT = "newer_weighing"
# The weighing was corrected; undoing that correction comes first.
CORRECTED_SINCE = "corrected"

# --- The values that entries change, and that an undo needs unchanged ----------------------------


def exists(spool_id: UUID) -> str:
    """Ends when the spool is deleted for good."""
    return f"spool.exists:{spool_id}"


def anchor(spool_id: UUID) -> str:
    """The last absolute amount of the spool."""
    return f"spool.anchor:{spool_id}"


def correction_of(weigh_in_id: UUID) -> str:
    """Ends when this weighing is corrected: its number or its empty weight."""
    return f"weigh_in.corrected:{weigh_in_id}"


def empty_weight(spool_id: UUID) -> str:
    return f"spool.tare:{spool_id}"


def in_use(spool_id: UUID) -> str:
    return f"spool.in_use:{spool_id}"


def place(spool_id: UUID) -> str:
    """The slot that the spool is in."""
    return f"spool.place:{spool_id}"


def described(spool_id: UUID, field: str) -> str:
    return f"spool.{field}:{spool_id}"


def slot_content(printer_id: UUID, kind: SlotKind, channel: int | None) -> str:
    return f"slot:{printer_id}:{kind}:{channel or ''}"


def usage(attempt_id: UUID) -> str:
    """Also ``service.usage_value``, for a caller that writes the entry of a settlement."""
    return f"print.usage:{attempt_id}"


def while_unchanged(*values: str) -> UndoRule:
    """Can be undone as long as these are still what the entry made of them."""
    return UndoRule(possible=True, depends_on=values)


def changed(*values: str) -> dict[str, str]:
    """The ``ends_undo`` of an entry that gives these a new value."""
    return dict.fromkeys(values, CHANGED_SINCE)


# --- Finding the entry that is corrected ----------------------------------------------------------

# Newest first, so the entry of what counts now is among the first few.
_LOOK_BACK = 50
# Everything since a moment, which is short ago nearly always.
_MANY = 1000


def entry_of_reading(session: Session, reading: WeighIn) -> ActivityEntry | None:
    """None for the first amount, which has no entry beside that of the spool itself."""
    return _entry_with(
        session,
        reading.spool_id,
        ("spool.weighed", "spool.amount_estimated", "ledger.adjusted"),
        "weigh_in_id",
        str(reading.id),
    )


def entry_that_saved_tare(session: Session, spool_id: UUID, tare_id: str) -> ActivityEntry | None:
    """The weighing that this empty weight was entered with. None: it was entered another way."""
    return _entry_with(session, spool_id, ("spool.weighed",), "tare_id", tare_id)


def entry_of_slot_content(
    session: Session, spool_id: UUID, interval_id: UUID
) -> ActivityEntry | None:
    """The change that recorded this content of a slot. ``spool_id``: a spool that it is about."""
    return _entry_with(session, spool_id, ("slot.assigned",), "interval_id", str(interval_id))


def undone_slot_changes(session: Session, spool_id: UUID) -> list[ActivityEntry]:
    """The undos of slot changes about this spool that still count, and what was put back."""
    wanted = ActivityFilter(item_ids=(spool_id,), actions=("slot.undone", "slot.put_back"))
    entries, _ = activity.list_events(session, wanted, limit=_LOOK_BACK)

    return [entry for entry in entries if entry.undo.availability is not UndoAvailability.UNDONE]


def slot_changes_undone_since(
    session: Session, printer_id: UUID, since: datetime
) -> list[ActivityEntry]:
    """The changes of a slot of this printer that counted at that moment and are undone now."""
    wanted = ActivityFilter(since=since, target_types=("printer",), actions=("slot.undone",))
    entries, _ = activity.list_events(session, wanted, limit=_MANY)
    found = []

    for entry in entries:
        if entry.target_id != printer_id or entry.undo.availability is UndoAvailability.UNDONE:
            continue

        step = entry
        # Undone and put back in turns: the last step until then says whether it counted.
        said_then: ActivityEntry | None = None

        while step.undoes_event_id is not None:
            step = activity.get_event(session, step.undoes_event_id)

            if said_then is None and step.recorded_at <= since:
                said_then = step

        if said_then is not None and said_then.action != "slot.undone":
            found.append(step)

    return found


def entry_of_settlement(session: Session, attempt_id: UUID, number: int) -> ActivityEntry | None:
    return _entry_with(
        session,
        attempt_id,
        ("ledger.consumed", "ledger.corrected", "ledger.consumed_together"),
        SETTLEMENT_NUMBER_FACT,
        number,
    )


def _entry_with(
    session: Session, item_id: UUID, actions: Iterable[str], fact: str, value: object
) -> ActivityEntry | None:
    wanted = ActivityFilter(item_ids=(item_id,), actions=tuple(actions))
    entries, _ = activity.list_events(session, wanted, limit=_LOOK_BACK)

    return next((entry for entry in entries if _facts(entry, item_id).get(fact) == value), None)


def _facts(entry: ActivityEntry, item_id: UUID) -> dict[str, Any]:
    """An entry about several prints has the facts of each print with its item."""
    of_item = next((item.facts for item in entry.items if item.id == item_id), {})

    return {**entry.facts, **of_item}
