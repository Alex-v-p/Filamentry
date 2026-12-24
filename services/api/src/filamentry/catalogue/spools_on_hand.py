"""What is in the printer now, and the one spool that a typed code names."""

from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.catalogue.schemas import (
    CatalogueSuggestions,
    LoadedSpools,
    SlotOut,
    SpoolSuggestion,
)
from filamentry.library import service as library
from filamentry.planner.contracts import SpoolRef
from filamentry.printer import service as printer
from filamentry.printer.contracts import SourceKind
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotContent, SlotState, SpoolStock


def loaded_spools(session: Session) -> LoadedSpools:
    """What the owner set, also while the printer is offline."""
    source = printer.source_state(session)
    places = spools.slot_states(session, source.printer_id, source.channels)
    named = [place.spool_id for place in (*places.slots, places.holder) if place.spool_id]
    stock = {one.spool_id: _ref(one) for one in spools.list_stock(session, named)}
    has_printer = source.kind is not SourceKind.OFF

    return LoadedSpools(
        source=source.kind,
        has_printer=has_printer,
        slots=[_slot(place, stock) for place in places.slots],
        slots_known=not source.has_unreported_slots,
        holder=_slot(places.holder, stock),
        can_be_chosen=has_printer or places.holder.content is SlotContent.SPOOL,
    )


def _slot(place: SlotState, stock: dict[UUID, SpoolRef]) -> SlotOut:
    return SlotOut(
        slot_kind=place.slot_kind,
        channel=place.channel,
        content=place.content,
        spool=stock.get(place.spool_id) if place.spool_id else None,
    )


def _ref(stock: SpoolStock) -> SpoolRef:
    return SpoolRef(stock.spool_id, stock.label, stock.code)


def suggest(session: Session, text: str) -> CatalogueSuggestions:
    """Models, tags and collections while typing, and above them the spool of a whole code."""
    stock = spools.find_by_code(session, text)

    return CatalogueSuggestions(
        spool=None if stock is None else _suggestion(stock),
        library=library.suggest(session, text),
    )


def _suggestion(stock: SpoolStock) -> SpoolSuggestion:
    return SpoolSuggestion(
        spool=_ref(stock),
        material=stock.material,
        colour_name=stock.colour_name,
        colour_hex=stock.colour_hex,
        # The sum can end just below 0; there is never less than nothing on a spool.
        net_g=None if stock.net_g is None else max(stock.net_g, Decimal(0)),
        is_used_up=stock.retired,
        is_demo=stock.simulated,
    )
