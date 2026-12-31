"""Which filaments a print uses and from which slots, as far as anybody knows.

What the printer says about its slots and what the linked plate needs, side by side. The plate never
says from which slot a filament comes, so that follows from the material and colour that the owner
put there.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, EstimateState, PlateRequirement
from filamentry.printer import used_slots
from filamentry.printer.contents import known_plate, used_channels
from filamentry.printer.contracts import AttemptState, Capability, CapabilitySupport
from filamentry.printer.models import Attempt, Job, Printer
from filamentry.printer.own_slots import slots_id
from filamentry.printer.results import is_by_hand
from filamentry.printer.saved_form import as_usage, waiting_form
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotKind, SpoolStock, UsageLine
from filamentry.spools.print_contracts import KnownContent, PrintUse


@dataclass(frozen=True)
class _Slot:
    kind: SlotKind
    channel: int | None = None


@dataclass(frozen=True)
class _Plate:
    """The filaments that the linked plate needs, and what its estimate is worth."""

    needed: Sequence[ChannelRequirement]
    # Its known grams count, also without a print time.
    has_current_grams: bool
    waste_missing: bool


_KNOWN = TypeAdapter(list[KnownContent])

_NO_PLATE = _Plate((), has_current_grams=False, waste_missing=False)


def uses_of(session: Session, attempt: Attempt, job: Job | None) -> tuple[PrintUse, ...]:
    """One per slot that it surely prints from, else one per filament of its plate.

    The spools that the owner named in its form come with them. For a print logged by hand they are
    all there is: no printer said anything about it. The slots then only bring what was said about
    them since (``note_logged``).
    """
    printer = session.get(Printer, attempt.printer_id) if attempt.printer_id else None
    plate = _plate_of(session, attempt)
    named = _uses_named(session, attempt, printer, plate)

    if named and is_by_hand(attempt):
        return named

    slots = _slots_used(printer, job) or _noted_slots(session, attempt, printer, plate)

    if printer is None or not slots:
        # The plate never says from which slot: the owner can put filament 1 of the slicer in 3.
        reported = tuple(_use(None, need, plate, has_estimate=True) for need in plate.needed)

        if is_by_hand(attempt):
            known = _known_to(attempt)

            return tuple(replace(use, known_when_named=known) for use in reported or (PrintUse(),))
    else:
        in_slot = _filaments_loaded(session, attempt, slots)
        reported = _uses_of_slots(slots, plate, in_slot)
        if is_by_hand(attempt):
            return tuple(replace(use, unassigned_manual=True) for use in reported)

    told = {(use.slot_kind, use.channel) for use in reported}
    added = tuple(use for use in named if (use.slot_kind, use.channel) not in told)

    return (*reported, *added)


def _uses_named(
    session: Session, attempt: Attempt, printer: Printer | None, plate: _Plate
) -> tuple[PrintUse, ...]:
    """What the lines of its form say: a kept form, or the confirmed usage of a logged print.

    Of an observed print, a spool that was in a slot at the start stands there under that slot, so
    that a swap during the print, also one that is entered later, brings its other spool. For a
    print logged by hand ``spools`` looks up the slot itself (``PrintUse.known_when_named``).
    """
    kept = waiting_form(attempt)
    lines: Sequence[UsageLine] = kept.lines or () if kept else ()

    if not kept and is_by_hand(attempt):
        lines = as_usage(attempt.usage_lines)

    # A proposal on an omitted line only records what the slot rule suggested.
    lines = tuple(line for line in lines if not line.from_slot_uncertainty)
    named = [line.spool_id for line in lines if line.spool_id is not None]
    stock = {one.spool_id: one for one in spools.list_stock(session, named)} if named else {}
    slots = {} if is_by_hand(attempt) else _slots_at_start(session, attempt)
    known = _known_to(attempt) if is_by_hand(attempt) else None
    uses: dict[object, PrintUse] = {}

    for line in lines:
        if line.spool_id is None:
            # 0 g on an unknown spool says that there was no other spool.
            if line.grams != 0:
                unknown = _of_unknown_spool(plate)
                uses.setdefault(None, replace(unknown, known_when_named=known))

            continue

        if line.spool_id not in stock:
            continue

        needs = _needs_on([stock[line.spool_id]], plate.needed)
        slot = slots.get(line.spool_id)
        use = (
            _use(slot, needs[0], plate, has_estimate=True)
            if len(needs) == 1
            else _use_of_one_of(slot, needs)
        )

        use = replace(use, known_when_named=known)

        if slot is None:
            use = replace(use, chosen_spool_id=line.spool_id)

        uses.setdefault(slot or line.spool_id, use)

    return tuple(uses.values())


def _known_to(attempt: Attempt) -> tuple[KnownContent, ...]:
    return tuple(_KNOWN.validate_python(attempt.known_when_named))


def note_logged(session: Session, attempt: Attempt) -> None:
    """The owner logs a print by hand, and answers for everything that the slots say by now. What is
    entered later is news, whatever is saved about the print in between (D6, "Which lines" and
    route 37)."""
    if not is_by_hand(attempt):
        return

    attempt.known_when_named = _KNOWN.dump_python(_changes_by_now(session, attempt), mode="json")
    session.flush()


def note_replaced(session: Session, attempt: Attempt, replaced: Collection[UUID]) -> None:
    """The owner put another spool on the line of each of these, so they weren't in the print."""
    _note_changes_of(session, attempt, replaced)


def note_named(session: Session, attempt: Attempt, named: Collection[UUID]) -> None:
    """A later form names these for the first time. What the slots say about them by now says from
    which slot their grams came (D4, criterion 64). That takes the place of what was known about
    them before: a slot that was corrected in the meantime isn't theirs any more."""
    _note_changes_of(session, attempt, named, instead=True)


def _note_changes_of(
    session: Session, attempt: Attempt, spool_ids: Collection[UUID], *, instead: bool = False
) -> None:
    """``instead``: what was known about these spools until now no longer counts."""
    if not spool_ids or not is_by_hand(attempt):
        return

    known = {one for one in _known_to(attempt) if not (instead and one.spool_id in spool_ids)}
    known |= {one for one in _changes_by_now(session, attempt) if one.spool_id in spool_ids}
    attempt.known_when_named = _KNOWN.dump_python(sorted(known, key=str), mode="json")
    session.flush()


def _changes_by_now(session: Session, attempt: Attempt) -> list[KnownContent]:
    return spools.contents_so_far(session, _slots_of(attempt))


def _slots_of(attempt: Attempt) -> UUID:
    return slots_id(attempt.printer_id, simulated=attempt.simulated)


def _of_unknown_spool(plate: _Plate) -> PrintUse:
    """It is one of the filaments of the plate; without a plate it can be anything."""
    return _use_of_one_of(None, plate.needed)


def _slots_at_start(session: Session, attempt: Attempt) -> dict[UUID, _Slot]:
    if attempt.started_at is None:
        return {}

    return {
        one.spool_id: _Slot(one.slot_kind, one.channel)
        for one in spools.slots_at(session, _slots_of(attempt), attempt.started_at)
        if one.spool_id is not None and one.slot_kind is not SlotKind.UNKNOWN
    }


def _plate_of(session: Session, attempt: Attempt) -> _Plate:
    plate = known_plate(session, attempt.plate_id)

    if plate is None:
        return _NO_PLATE

    state = imports.states_of_known_grams(session, [plate.plate_id]).get(plate.plate_id)

    return _Plate(
        needed=used_channels(plate),
        has_current_grams=state is EstimateState.CURRENT,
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


def _noted_slots(
    session: Session, attempt: Attempt, printer: Printer | None, plate: _Plate
) -> list[_Slot]:
    """The slots that were seen in use one by one. Only when they are surely all of them: the print
    ended, and there are as many as its plate has filaments."""
    if printer is None or not plate.needed or attempt.state == AttemptState.RUNNING:
        return []

    channels = used_slots.noted(session, attempt.id)

    if len(channels) != len(plate.needed):
        return []

    return [_Slot(SlotKind.FEEDER, channel) for channel in channels]


def _filaments_loaded(
    session: Session, attempt: Attempt, slots: Sequence[_Slot]
) -> dict[_Slot, list[SpoolStock]]:
    """What the owner said was in these slots during the print."""
    start = attempt.started_at or attempt.ended_after or attempt.ended_by
    in_slot: dict[_Slot, list[SpoolStock]] = {slot: [] for slot in slots}

    if start is None:
        return in_slot

    during = spools.slots_during(session, _slots_of(attempt), start, attempt.ended_by)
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
        # A reported slot identifies the physical spool, never its unknown material.
        # Even the only remaining filament on the plate is not evidence of compatibility.
        if in_slot[slot] and all(one.material is None for one in in_slot[slot]):
            uses.append(_use_of_one_of(slot, ()))
            continue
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
    grams = need.grams if has_estimate and plate.has_current_grams else None

    return PrintUse(
        material=need.material,
        colour_name=need.colour_name,
        colour_hex=need.colour_hex,
        slot_kind=None if slot is None else slot.kind,
        channel=None if slot is None else slot.channel,
        estimate_g=grams,
        waste_missing=grams is not None and plate.waste_missing,
    )


def _use_of_one_of(slot: _Slot | None, needs: Sequence[ChannelRequirement]) -> PrintUse:
    """Only what all of these have in common is known. None of it leaves a spool out wrongly."""
    materials = {need.material for need in needs}
    colours = {imports.colour_name(need.colour_name, need.colour_hex) for need in needs}

    return PrintUse(
        material=materials.pop() if len(materials) == 1 else None,
        colour_name=colours.pop() if len(colours) == 1 else None,
        slot_kind=None if slot is None else slot.kind,
        channel=None if slot is None else slot.channel,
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
