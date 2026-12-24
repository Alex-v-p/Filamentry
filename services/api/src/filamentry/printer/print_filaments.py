"""Which filaments a print uses and from which slots, as far as anybody knows.

What the printer says about its slots and what the linked plate needs, side by side. The plate never
says from which slot a filament comes, so that follows from the material and colour that the owner
put there.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, EstimateState, PlateRequirement
from filamentry.printer.contents import known_plate, used_channels
from filamentry.printer.contracts import Capability, CapabilitySupport
from filamentry.printer.models import Attempt, Job, Printer
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotKind, SpoolStock
from filamentry.spools.print_contracts import PrintUse


@dataclass(frozen=True)
class _Slot:
    kind: SlotKind
    channel: int | None = None


@dataclass(frozen=True)
class _Plate:
    """The filaments that the linked plate needs, and what its estimate is worth."""

    needed: Sequence[ChannelRequirement]
    has_current_estimate: bool
    waste_missing: bool


_NO_PLATE = _Plate((), has_current_estimate=False, waste_missing=False)


def uses_of(session: Session, attempt: Attempt, job: Job | None) -> tuple[PrintUse, ...]:
    """One per slot that it surely prints from, else one per filament of its plate."""
    printer = session.get(Printer, attempt.printer_id) if attempt.printer_id else None
    plate = _plate_of(session, attempt)
    slots = _slots_used(printer, job)

    if printer is None or not slots:
        # The plate never says from which slot: the owner can put filament 1 of the slicer in 3.
        return tuple(_use(None, need, plate, has_estimate=True) for need in plate.needed)

    in_slot = _filaments_loaded(session, attempt, printer, slots)

    return _uses_of_slots(slots, plate, in_slot)


def _plate_of(session: Session, attempt: Attempt) -> _Plate:
    plate = known_plate(session, attempt.plate_id)

    if plate is None:
        return _NO_PLATE

    state = imports.estimate_states(session, [plate.plate_id]).get(plate.plate_id)

    return _Plate(
        needed=used_channels(plate),
        has_current_estimate=state is EstimateState.CURRENT,
        waste_missing=waste_missing(session, plate),
    )


def waste_missing(session: Session, plate: PlateRequirement) -> bool:
    """Whether the estimate of this plate probably leaves out what a change of colour takes."""
    files = imports.model_facts(session, [plate.model_id]).get(plate.model_id)

    return files is not None and any(
        one.waste_missing for one in files.plates if one.plate_id == plate.plate_id
    )


def _slots_used(printer: Printer | None, job: Job | None) -> list[_Slot]:
    """The slots it certainly prints from. Empty when nobody knows."""
    if printer is None:
        return []

    if job is not None and job.channels:
        return [_Slot(SlotKind.FEEDER, channel) for channel in sorted(set(job.channels))]

    return [] if has_slots(printer) else [_Slot(SlotKind.EXTERNAL)]


def _filaments_loaded(
    session: Session, attempt: Attempt, printer: Printer, slots: Sequence[_Slot]
) -> dict[_Slot, list[SpoolStock]]:
    """What the owner said was in these slots during the print."""
    start = attempt.started_at or attempt.ended_after or attempt.ended_by
    in_slot: dict[_Slot, list[SpoolStock]] = {slot: [] for slot in slots}

    if start is None:
        return in_slot

    during = spools.slots_during(session, printer.id, start, attempt.ended_by)
    loaded = [one.spool_id for one in during if one.spool_id is not None]
    stock = {one.spool_id: one for one in spools.list_stock(session, loaded)} if loaded else {}

    for one in during:
        slot = _Slot(one.slot_kind, one.channel)

        if slot in in_slot and one.spool_id in stock:
            in_slot[slot].append(stock[one.spool_id])

    return in_slot


def _uses_of_slots(
    slots: Sequence[_Slot], plate: _Plate, in_slot: Mapping[_Slot, Sequence[SpoolStock]]
) -> tuple[PrintUse, ...]:
    """Which filament of the plate a slot has is known by its material and colour only.

    Another number of slots than filaments, or two filaments of the same kind, leave open which
    estimate is whose. The filament that is left over belongs to the slot that is left over.
    """
    found = {slot: _needs_on(in_slot[slot], plate.needed) for slot in slots}
    claimed = [need for needs in found.values() for need in needs]
    slots_left = [slot for slot in slots if not found[slot]]
    needs_left = [need for need in plate.needed if need not in claimed]
    is_one_to_one = len(slots) == len(plate.needed)
    uses = []

    for slot in slots:
        needs = found[slot]

        if not needs and len(slots_left) == len(needs_left) == 1:
            needs = needs_left

        if len(needs) == 1:
            is_only_slot = claimed.count(needs[0]) <= 1
            # Another filament is in the slot than the estimate is for.
            is_another = not found[slot] and bool(in_slot[slot])
            has_estimate = is_one_to_one and is_only_slot and not is_another
            uses.append(_use(slot, needs[0], plate, has_estimate=has_estimate))
        else:
            uses.append(_use_of_one_of(slot, needs or needs_left))

    return tuple(uses)


def _needs_on(
    stock: Sequence[SpoolStock], needed: Sequence[ChannelRequirement]
) -> list[ChannelRequirement]:
    return [need for need in needed if any(is_same_filament(one, need) for one in stock)]


def _use(
    slot: _Slot | None, need: ChannelRequirement, plate: _Plate, *, has_estimate: bool
) -> PrintUse:
    grams = need.grams if has_estimate and plate.has_current_estimate else None

    return PrintUse(
        material=need.material,
        colour_name=need.colour_name,
        colour_hex=need.colour_hex,
        slot_kind=None if slot is None else slot.kind,
        channel=None if slot is None else slot.channel,
        estimate_g=grams,
        waste_missing=grams is not None and plate.waste_missing,
    )


def _use_of_one_of(slot: _Slot, needs: Sequence[ChannelRequirement]) -> PrintUse:
    """Only what all of these have in common is known. None of it leaves a spool out wrongly."""
    materials = {need.material for need in needs}
    colours = {imports.colour_name(need.colour_name, need.colour_hex) for need in needs}

    return PrintUse(
        material=materials.pop() if len(materials) == 1 else None,
        colour_name=colours.pop() if len(colours) == 1 else None,
        slot_kind=slot.kind,
        channel=slot.channel,
    )


def has_slots(printer: Printer) -> bool:
    support = printer.capabilities.get(Capability.CHANNELS)

    return support not in (None, CapabilitySupport.UNSUPPORTED)


def is_same_filament(stock: SpoolStock, need: ChannelRequirement) -> bool:
    """Certainly the same material and colour. Colours are compared by name, never by code."""
    return is_same_name(stock.material, need.material) and is_same_name(
        imports.colour_name(stock.colour_name, stock.colour_hex),
        imports.colour_name(need.colour_name, need.colour_hex),
    )


def is_same_name(one: str | None, other: str | None) -> bool:
    return one is not None and other is not None and one.casefold() == other.casefold()
