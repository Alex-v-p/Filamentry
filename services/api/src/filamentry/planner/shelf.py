"""The spools as they are now, with what new plates can get from each."""

from collections.abc import Collection
from decimal import Decimal
from functools import cached_property
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.planner.accepting.extra_wanted import extra_wanted
from filamentry.planner.contracts import PrintRef, SlotRef, SpoolRef
from filamentry.planner.on_hand import OnHand, SpoolOnHand
from filamentry.planner.plan_contracts import ExtraWanted
from filamentry.printer import service as printer
from filamentry.printer.contracts import PrintEnd, SourceKind
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotContent, SlotKind, SpoolStock
from filamentry.spools.free_filament_types import FreeFilament, HeldAs


class Shelf:
    """The spools of both kinds, with what new plates can get from each.

    What new figures of planned prints ask beyond their reservation is taken off here, and nowhere
    after this (criterion 59).
    """

    def __init__(self, session: Session) -> None:
        self._session = session
        self._source = printer.source_state(session)
        self._stock = spools.list_stock(session)
        # What each spool gives is the rule of ``spools``; this only adds which print is in the way.
        self._free = spools.free_filament(session, [stock.spool_id for stock in self._stock])
        self._prints = printer.unsettled_prints(session)
        self._ready: dict[tuple[bool, bool, frozenset[UUID]], OnHand] = {}
        places = spools.slot_states(session, self._source.slots_id, self._source.channels)
        all_places = (*places.slots, places.holder)
        self._loaded = {place.spool_id for place in all_places if place.spool_id is not None}
        unknown = [
            SlotRef(place.slot_kind, place.channel)
            for place in all_places
            if place.content is SlotContent.UNKNOWN
        ]
        # A spool that is in the printer in an unknown place takes one of them.
        placed_somewhere = sum(place.slot_kind is SlotKind.UNKNOWN for place in places.slots)
        self._unknown_slots = tuple(unknown[: max(len(unknown) - placed_somewhere, 0)])

    @cached_property
    def extra(self) -> tuple[ExtraWanted, ...]:
        """What planned prints need beyond their reservation."""
        return extra_wanted(self._session)

    def on_hand(
        self, *, for_sample: bool, loaded_only: bool, own_runs: frozenset[UUID] = frozenset()
    ) -> OnHand:
        """``own_runs``: planned prints that are part of the question themselves, so what they ask
        more isn't taken off."""
        # Spools don't mix (D0): a sample model uses sample spools while the recorded demo is the
        # source. Every other new print uses the owner's own.
        uses_samples = for_sample and self._source.kind is SourceKind.DEMO
        key = (uses_samples, loaded_only, own_runs)

        if key not in self._ready:
            self._ready[key] = OnHand(
                spools=tuple(
                    self._spool(stock, own_runs)
                    for stock in self._stock
                    if stock.simulated == uses_samples and stock.material is not None
                ),
                unknown_slots=self._unknown_slots if loaded_only else (),
                has_unreported_slots=loaded_only and self._source.has_unreported_slots,
                loaded_only=loaded_only,
            )

        return self._ready[key]

    def _spool(self, stock: SpoolStock, own_runs: Collection[UUID]) -> SpoolOnHand:
        if stock.material is None:
            raise ValueError("A spool without a material cannot be matched automatically.")
        free = self._free[stock.spool_id]
        blocking = {hold.print_id for hold in free.holds if hold.held_as is HeldAs.WHOLE_SPOOL}
        wanted_g = sum(
            (
                one.extra_g
                for one in self.extra
                if one.spool_id == stock.spool_id and one.run_id not in own_runs
            ),
            Decimal(0),
        )

        return SpoolOnHand(
            ref=SpoolRef(stock.spool_id, stock.label, stock.code),
            material=stock.material,
            colour_name=imports.colour_name(stock.colour_name, stock.colour_hex),
            free_g=_less(free.new_plates_g, wanted_g),
            at_most_g=_less(_free_without(free, blocking), wanted_g),
            is_loaded=stock.spool_id in self._loaded,
            used_by=self._first_of(blocking),
        )

    def _first_of(self, print_ids: Collection[UUID | None]) -> PrintRef | None:
        """The oldest of the prints that keep the whole spool."""
        if not print_ids:
            return None

        for one in self._prints:
            if one.attempt_id in print_ids:
                return PrintRef(one.attempt_id, one.name, one.end)

        # A confirmed print that got this spool later: its own record doesn't say so yet.
        [print_id, *_] = sorted(one for one in print_ids if one is not None)

        return PrintRef(print_id, None, PrintEnd.ENDED)


def _less(grams: Decimal | None, wanted_g: Decimal) -> Decimal | None:
    return None if grams is None else max(grams - wanted_g, Decimal(0))


def _free_without(free: FreeFilament, blocking: Collection[UUID | None]) -> Decimal | None:
    """The most that new plates can get once these prints are settled. None: never weighed."""
    if free.net_g is None:
        return None

    kept = [
        hold.grams
        for hold in free.holds
        if hold.counts and hold.grams is not None and hold.print_id not in blocking
    ]

    return max(free.net_g - sum(kept, Decimal(0)), Decimal(0))
