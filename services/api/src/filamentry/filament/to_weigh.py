"""Which spool to weigh first, and which one next (D4, "Weigh")."""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.filament.listing import needs_weighing
from filamentry.filament.reading import FilamentNow
from filamentry.filament.schemas_weighing import SpoolToWeigh
from filamentry.printer import service as printer
from filamentry.spools import service as spools
from filamentry.spools.administration import SpoolDetails
from filamentry.spools.contracts import SlotKind
from filamentry.spools.free_filament_types import AmountCertainty
from filamentry.spools.print_contracts import NotMeasured, NotMeasuredReason

_FIRST = (AmountCertainty.UNKNOWN, AmountCertainty.PROBABLY_EMPTY, AmountCertainty.AT_MOST)


def spool_to_weigh(
    session: Session, *, weighed: Collection[UUID] = (), is_next: bool = False
) -> SpoolToWeigh:
    """The spool of the last ended print, else the first that needs it.

    ``is_next``: for "Save and weigh next", which goes by need only and leaves out ``weighed``, the
    spools that were weighed since the drawer opened.
    """
    now = FilamentNow(session)
    own = [one for one in now.in_use if not one.stock.simulated]
    # The samples are left out as soon as there is something of the owner's own.
    offered = own or now.in_use
    chosen = None if is_next else _of_last_print(session, offered, simulated=not own)

    if chosen is None:
        waiting = [
            one
            for one in offered
            if one.stock.spool_id not in weighed and needs_weighing(now.free[one.stock.spool_id])
        ]
        chosen = min(waiting, key=lambda one: _need(now, one, is_next=is_next), default=None)

    return SpoolToWeigh(spool=None if chosen is None else now.ref(chosen.stock.spool_id))


def _need(now: FilamentNow, one: SpoolDetails, *, is_next: bool) -> tuple[object, ...]:
    name = one.stock.label.casefold()
    measured_at = one.stock.measured_at
    by_age = (False, name) if measured_at is None else (True, measured_at, name)

    # Next: never weighed first, then the oldest reading.
    if is_next:
        return by_age

    certainty = now.free[one.stock.spool_id].certainty

    return (_FIRST.index(certainty), name) if certainty in _FIRST else (len(_FIRST), *by_age)


def _of_last_print(
    session: Session, offered: Collection[SpoolDetails], *, simulated: bool
) -> SpoolDetails | None:
    """A spool that it used and that wasn't weighed since; of two the one in the lowest slot."""
    attempt_id = printer.last_ended_print(session, simulated=simulated)

    if attempt_id is None:
        return None

    not_weighed = {
        spool_id
        for spool_id, found in spools.measured_by_weighing(session, attempt_id).items()
        if isinstance(found, NotMeasured) and found.reason is NotMeasuredReason.NOT_WEIGHED
    }
    by_id = {one.stock.spool_id: one for one in offered}
    used = [
        (one.slot_kind is not SlotKind.FEEDER, one.channel or 0, one.spool_id)
        for one in spools.spools_of_print(session, attempt_id)
        if one.spool_id in not_weighed and one.spool_id in by_id
    ]

    if used:
        *_, first = min(used, key=lambda one: one[:2])

        return by_id[first] if first is not None else None

    # Confirmed on a spool that wasn't in its slot: the ledger knows it, the slots don't.
    return next((one for spool_id, one in by_id.items() if spool_id in not_weighed), None)
