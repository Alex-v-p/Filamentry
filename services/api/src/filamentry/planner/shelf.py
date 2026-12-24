"""The spools as they are now, with what new plates can get from each."""

from collections.abc import Sequence
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.imports import service as imports
from filamentry.planner.contracts import PrintRef, SlotRef, SpoolRef
from filamentry.planner.engine.reserve import reserve_grams
from filamentry.planner.on_hand import OnHand, SpoolOnHand
from filamentry.printer import service as printer
from filamentry.printer.contracts import (
    PrintFilament,
    SourceKind,
    SpoolOfPrint,
    UnsettledPrint,
)
from filamentry.spools import service as spools
from filamentry.spools.contracts import AmountState, SlotContent, SlotKind, SpoolStock
from filamentry.spools.service import (
    Anchor,
    AnchorKind,
    LinkedEstimate,
    PrintOnSpool,
    SpoolFacts,
    UsedStretch,
)


class Shelf:
    """The spools of both kinds, with what new plates can get from each."""

    def __init__(self, session: Session) -> None:
        self._source = printer.source_state(session)
        self._stock = spools.list_stock(session)
        self._prints = printer.unsettled_prints(session)
        self._ready: dict[tuple[bool, bool], OnHand] = {}
        places = spools.slot_states(session, self._source.printer_id, self._source.channels)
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

    def on_hand(self, *, for_sample: bool, loaded_only: bool) -> OnHand:
        # Spools don't mix (D0): a sample model uses sample spools while the recorded demo is the
        # source. Every other new print uses the owner's own.
        uses_samples = for_sample and self._source.kind is SourceKind.DEMO
        key = (uses_samples, loaded_only)

        if key not in self._ready:
            self._ready[key] = OnHand(
                spools=tuple(
                    self._spool(stock) for stock in self._stock if stock.simulated == uses_samples
                ),
                unknown_slots=self._unknown_slots if loaded_only else (),
                has_unreported_slots=loaded_only and self._source.has_unreported_slots,
                loaded_only=loaded_only,
            )

        return self._ready[key]

    def _spool(self, stock: SpoolStock) -> SpoolOnHand:
        on_spool = [
            (one, found)
            for one in self._prints
            if (found := _print_on_spool(one, stock.spool_id)) is not None
        ]
        blocking = [one for one, found in on_spool if _is_held_whole(_facts(stock, [found]))]
        others = [found for one, found in on_spool if one not in blocking]
        blocker = blocking[0] if blocking else None

        return SpoolOnHand(
            ref=SpoolRef(stock.spool_id, stock.label, stock.code),
            material=stock.material,
            colour_name=imports.colour_name(stock.colour_name, stock.colour_hex),
            free_g=_free_g(stock, [found for _, found in on_spool]),
            at_most_g=_free_g(stock, others),
            is_loaded=stock.spool_id in self._loaded,
            used_by=None
            if blocker is None
            else PrintRef(blocker.attempt_id, blocker.name, blocker.end),
        )


def _free_g(stock: SpoolStock, prints: Sequence[PrintOnSpool]) -> Decimal | None:
    """What new plates can get, by the one rule of ``spools``. None: it was never weighed."""
    free = spools.what_is_free(_facts(stock, prints), now=utc_now()).new_plates_g

    if free is None:
        return None

    # Until the planner has plans, nothing is reserved and this takes nothing off.
    return max(free - stock.reserved_g, Decimal(0))


def _is_held_whole(facts: SpoolFacts) -> bool:
    return any(hold.grams is None for hold in spools.what_is_free(facts, now=utc_now()).holds)


def _facts(stock: SpoolStock, prints: Sequence[PrintOnSpool]) -> SpoolFacts:
    """The balance already has every confirmed use, so it stands at the last weighing."""
    anchor = None

    if stock.net_g is not None and stock.measured_at is not None:
        kind = AnchorKind.ROUGH if stock.amount_state is AmountState.ROUGH else AnchorKind.WEIGHED
        anchor = Anchor(stock.net_g, stock.measured_at, stock.measured_at, kind)

    return SpoolFacts(anchor=anchor, prints=tuple(prints))


def _print_on_spool(one: UnsettledPrint, spool_id: UUID) -> PrintOnSpool | None:
    """The print as the rule for free filament wants it. None: it doesn't use this spool."""
    uses = [
        (filament, place)
        for filament in one.filaments
        for place in filament.spools
        if place.spool_id == spool_id
    ]

    if not uses:
        return None

    is_certain = any(place.is_certain for _, place in uses)
    is_confirmed = is_certain and all(filament.is_confirmed for filament, _ in uses)
    joined = [place.joined_at for _, place in uses]

    return PrintOnSpool(
        print_id=one.attempt_id,
        label=one.name,
        began_at=None if None in joined else min(at for at in joined if at is not None),
        seen_running_until=one.seen_running_until,
        ended_by=one.ended_by,
        is_estimated=all(filament.estimate_g is not None for filament, _ in uses),
        estimates=tuple(
            LinkedEstimate(
                channel=filament.channel,
                reserved_g=reserve_grams(filament.estimate_g) or Decimal(0),
                estimate_g=filament.estimate_g,
                waste_missing=filament.waste_missing,
            )
            for filament, _ in uses
            if filament.estimate_g is not None
        ),
        used=tuple(_unknown_use(one, filament, place) for filament, place in uses)
        if is_confirmed
        else None,
        is_certain=is_certain,
    )


def _unknown_use(one: UnsettledPrint, filament: PrintFilament, place: SpoolOfPrint) -> UsedStretch:
    """Confirmed with "Don't know yet"."""
    return UsedStretch(None, place.joined_at, one.ended_by, channel=filament.channel)
