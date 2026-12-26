"""Which filaments a print uses and from which slots, as far as anybody knows.

What the printer says about its slots and what the linked plate needs, side by side. The plate never
says from which slot a filament comes, so that follows from the material and colour that the owner
put there.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, EstimateState, PlateRequirement
from filamentry.printer import used_slots
from filamentry.printer.contents import known_plate, used_channels
from filamentry.printer.contracts import AttemptState, Capability, CapabilitySupport
from filamentry.printer.form_places import FormPlaces
from filamentry.printer.models import Attempt, Job, Printer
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
    has_current_estimate: bool
    waste_missing: bool


_KNOWN = TypeAdapter(list[KnownContent])

_NO_PLATE = _Plate((), has_current_estimate=False, waste_missing=False)


def uses_of(session: Session, attempt: Attempt, job: Job | None) -> tuple[PrintUse, ...]:
    """One per slot that it surely prints from, else one per filament of its plate.

    The spools that the owner named in its form come with them. For a print logged by hand they are
    all there is: no printer said anything about it. The slots then only bring what was said about
    them since (``note_named``).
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
    else:
        in_slot = _filaments_loaded(session, attempt, printer, slots)
        reported = _uses_of_slots(slots, plate, in_slot)

    told = {(use.slot_kind, use.channel) for use in reported}
    added = tuple(use for use in named if (use.slot_kind, use.channel) not in told)

    return (*reported, *added)


def _uses_named(
    session: Session, attempt: Attempt, printer: Printer | None, plate: _Plate
) -> tuple[PrintUse, ...]:
    """What the lines of its form say: a kept form, or the confirmed usage of a logged print.

    A spool that was in a slot at the start stands there under that slot, so that a swap during the
    print, also one that is entered later, brings its other spool. For one that wasn't in any,
    ``spools`` looks where it was put during the print.
    """
    kept = waiting_form(attempt)
    lines: Sequence[UsageLine] = kept.lines or () if kept else ()

    if not kept and is_by_hand(attempt):
        lines = as_usage(attempt.usage_lines)

    named = [line.spool_id for line in lines if line.spool_id is not None]
    stock = {one.spool_id: one for one in spools.list_stock(session, named)} if named else {}
    slots = _slots_at_start(session, attempt, printer)
    known = None
    uses: dict[object, PrintUse] = {}

    if is_by_hand(attempt):
        known = _known_beside(attempt, named)
        lines = _without_joined(session, attempt, printer, lines, slots)

    for line in lines:
        if line.spool_id is None:
            # 0 g on an unknown spool says that there was no other spool.
            if line.grams != 0:
                uses.setdefault(None, _of_unknown_spool(plate))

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


def _known_beside(attempt: Attempt, named: Collection[UUID]) -> tuple[KnownContent, ...]:
    known = _KNOWN.validate_python(attempt.known_when_named)

    return tuple(one for one in known if one.spool_id not in named)


def _without_joined(
    session: Session,
    attempt: Attempt,
    printer: Printer | None,
    lines: Sequence[UsageLine],
    at_start: Mapping[UUID, _Slot],
) -> list[UsageLine]:
    """Without the spools that were put in the slot of another line during the print: they come with
    that one."""
    start = _known_from(attempt)

    if printer is None or start is None:
        return list(lines)

    slots = dict(at_start)

    for one in spools.slots_during(session, printer.id, start, attempt.ended_by):
        if one.spool_id is not None and one.slot_kind is not SlotKind.UNKNOWN:
            slots.setdefault(one.spool_id, _Slot(one.slot_kind, one.channel))

    named = {line.spool_id for line in lines}
    taken = {slot for spool_id, slot in at_start.items() if spool_id in named}
    kept = []

    for line in lines:
        slot = None if line.spool_id is None else slots.get(line.spool_id)
        is_first = line.spool_id in at_start or slot not in taken

        if slot is None or is_first:
            kept.append(line)

        if slot is not None:
            taken.add(slot)

    return kept


def _known_from(attempt: Attempt) -> datetime | None:
    """The first moment at which a print logged by hand was certainly there."""
    logged_at = attempt.logged_on_recording_at or attempt.created_at
    known = [one for one in (attempt.ended_after, attempt.ended_by, logged_at) if one is not None]

    return attempt.started_at or min(known, default=None)


def note_named(
    session: Session, attempt: Attempt, places: FormPlaces, lines: Sequence[UsageLine]
) -> None:
    """The owner names the spools of a print logged by hand, and that is the answer for everything
    that the slots say by now. Only what is entered later brings another spool (D6, "Which lines").

    Not for a spool that the form asked for and these lines leave out: that one stays open.
    """
    start = _known_from(attempt)
    is_repeat = set(lines) == set(places.saved)

    if not is_by_hand(attempt) or attempt.printer_id is None or start is None or is_repeat:
        return

    left_out = {
        KnownContent(place.slot_kind, place.channel, place.spool_id)
        for place in places.left_out(lines)
        if place.slot_kind is not None
    }
    now = set(spools.contents_since(session, attempt.printer_id, start))
    before = set(_KNOWN.validate_python(attempt.known_when_named))
    known = sorted(before | (now - left_out), key=str)
    attempt.known_when_named = _KNOWN.dump_python(known, mode="json")
    session.flush()


def _of_unknown_spool(plate: _Plate) -> PrintUse:
    """It is one of the filaments of the plate; without a plate it can be anything."""
    return _use_of_one_of(None, plate.needed)


def _slots_at_start(
    session: Session, attempt: Attempt, printer: Printer | None
) -> dict[UUID, _Slot]:
    if printer is None or attempt.started_at is None:
        return {}

    return {
        one.spool_id: _Slot(one.slot_kind, one.channel)
        for one in spools.slots_at(session, printer.id, attempt.started_at)
        if one.spool_id is not None and one.slot_kind is not SlotKind.UNKNOWN
    }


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
