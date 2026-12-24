"""Why new plates can't use a spool now, per spool and per print (D4, "Unavailable spools")."""

from collections.abc import Iterable
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy.orm import Session

from filamentry.filament.reading import FilamentNow
from filamentry.filament.schemas_amounts import SlotRefOut, SpoolRefOut
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotKind
from filamentry.spools.free_filament_types import (
    FreeFilament,
    FreeUnknownUntil,
    HeldAs,
    Hold,
    HoldPhase,
)


class WhyNotFree(StrEnum):
    PRINT_RUNNING = "print_running"  # "a print is using it"
    PRINT_NOT_CONFIRMED = "print_not_confirmed"  # "a print that isn't confirmed used it"
    PRINT_MAY_USE = "print_may_use"  # "a print may be using it"
    GRAMS_UNKNOWN = "grams_unknown"  # "how much a print used is unknown"


_OF_PHASE = {
    HoldPhase.RUNNING: WhyNotFree.PRINT_RUNNING,
    HoldPhase.ENDED: WhyNotFree.PRINT_NOT_CONFIRMED,
    HoldPhase.GRAMS_UNKNOWN: WhyNotFree.GRAMS_UNKNOWN,
}

_UNTIL = {
    FreeUnknownUntil.PRINT_ENDS: WhyNotFree.PRINT_RUNNING,
    FreeUnknownUntil.PRINT_CONFIRMED: WhyNotFree.PRINT_NOT_CONFIRMED,
    FreeUnknownUntil.WEIGHED: WhyNotFree.GRAMS_UNKNOWN,
}


def why_not_free(free: FreeFilament) -> WhyNotFree | None:
    """None: new plates can use what is free. A print that surely uses the spool goes first."""
    found = {_why(hold) for hold in _whole_spool_holds(free)}

    for reason in WhyNotFree:
        if reason in found:
            return reason

    return None if free.free_unknown_until is None else _UNTIL[free.free_unknown_until]


def _why(hold: Hold) -> WhyNotFree:
    return _OF_PHASE[hold.phase] if hold.is_certain else WhyNotFree.PRINT_MAY_USE


def _whole_spool_holds(free: FreeFilament) -> list[Hold]:
    return [hold for hold in free.holds if hold.held_as is HeldAs.WHOLE_SPOOL]


# --- Per print ------------------------------------------------------------------------------------


class PrintInTheWay(BaseModel):
    """One print that keeps whole spools from new plates; the page makes one sentence of it.

    ``spools`` surely gave filament to it, and ``may_use`` only may have. ``unknown_slot``: nobody
    knows what was in that slot; null while the slot isn't known either, or when every spool is.
    """

    attempt_id: UUID
    name: str | None
    phase: HoldPhase
    spools: list[SpoolRefOut]
    may_use: list[SpoolRefOut]
    has_unknown_spool: bool
    unknown_slot: SlotRefOut | None


def prints_in_the_way(session: Session, now: FilamentNow) -> list[PrintInTheWay]:
    """Those that run first, then what waits, each by name."""
    holds: dict[UUID, list[tuple[UUID, Hold]]] = {}

    for details in now.in_use:
        spool_id = details.stock.spool_id

        for hold in _whole_spool_holds(now.free[spool_id]):
            if hold.print_id is not None:
                holds.setdefault(hold.print_id, []).append((spool_id, hold))

    found = [_in_the_way(session, now, print_id, held) for print_id, held in holds.items()]
    order = list(HoldPhase)

    return sorted(found, key=lambda one: (order.index(one.phase), one.name or "", one.attempt_id))


def _in_the_way(
    session: Session, now: FilamentNow, print_id: UUID, held: Iterable[tuple[UUID, Hold]]
) -> PrintInTheWay:
    held = list(held)
    _, first = held[0]
    gaps = [one for one in spools.spools_of_print(session, print_id) if one.spool_id is None]
    slot = None

    if gaps and gaps[0].slot_kind not in (None, SlotKind.UNKNOWN):
        slot = SlotRefOut(slot_kind=gaps[0].slot_kind, channel=gaps[0].channel)

    return PrintInTheWay(
        attempt_id=print_id,
        name=first.label,
        phase=first.phase,
        spools=[now.ref(spool_id) for spool_id, hold in held if hold.is_certain],
        may_use=[now.ref(spool_id) for spool_id, hold in held if not hold.is_certain],
        has_unknown_spool=any(not hold.is_certain for _, hold in held),
        unknown_slot=slot,
    )
