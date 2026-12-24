"""Public functions of the planner module. Other modules call these, never the tables.

Without a schedule: what a model needs, and whether the spools there are can print one copy of it.
The rule itself is in ``material_check``; here is what it goes by, read once for all models.
"""

import time
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_CEILING, Decimal
from functools import cached_property
from math import ceil
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.signals import Provenance
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, ModelFileFacts, PlateFacts
from filamentry.library import service as library
from filamentry.library.contracts import ImportedPrint, PartInfo, PartKind, PrintFact, PrintOutcome
from filamentry.library.schemas import PrintOut
from filamentry.library.schemas_browse import ModelSummary, PartStandingOut
from filamentry.planner.contracts import (
    FilamentNeed,
    GramsSource,
    MaterialVerdict,
    ModelNeeds,
    PartRef,
    PlanFacts,
    PlateNeed,
    PlateRef,
    PrintRef,
    SlotRef,
    SpoolRef,
)
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.reserve import reserve_grams
from filamentry.planner.material_check import OnHand, SpoolOnHand, judge, ran_out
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

# The page waits 15 s for an answer (D0). The rest of that is for reading and writing it.
CHECK_ALL_WITHIN_S = 10.0
# One hard model may not take the time of all others.
_LEAST_PER_MODEL_S = 1.0
# Only the clock ends a check.
_STEPS = 10**9

_GRAMS = Decimal("0.001")
_SOURCES = {
    Provenance.SLICER: GramsSource.SLICER,
    # Grams of any other origin were entered or accepted by the owner.
    Provenance.MANUAL: GramsSource.ENTERED,
}


def plan_facts(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, PlanFacts]:
    """What the accepted plan says per model. Empty until the planner has plans."""
    return {}


# --- What the models need -------------------------------------------------------------------------


def model_needs(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, ModelNeeds]:
    """The plates with the revisions in use, and their filament. Models that are gone are left out.

    Grams come from the estimate of a plate; a model with one part and no estimate goes by its last
    Good print.
    """
    summaries = library.model_summaries(session, model_ids)
    facts = imports.model_facts(session, [model.id for model in summaries])
    parts = _parts_on_plates(session, summaries, facts)

    return {
        model.id: _needs(session, model, facts[model.id], parts[model.id]) for model in summaries
    }


@dataclass(frozen=True)
class _PartOnPlate:
    """The part that a revision on a plate belongs to."""

    part_id: UUID
    name: str | None
    kind: PartKind
    quantity: int
    revision_in_use: UUID | None


# By the revision on the plate. One of which the part isn't known is left out.
type _PartsOnPlates = Mapping[UUID, _PartOnPlate]


def _parts_on_plates(
    session: Session, summaries: Sequence[ModelSummary], facts: Mapping[UUID, ModelFileFacts]
) -> dict[UUID, _PartsOnPlates]:
    """Per model, which part each revision on its plates belongs to.

    STOPGAP: the library has no question about the parts of several models at once, so this asks
    once per model with a test part or an optional part on a plate. The needed parts, also with an
    older revision on a plate, come for all models together.
    """
    on_plates = {
        model.id: {one.revision_id for plate in facts[model.id].plates for one in plate.contents}
        for model in summaries
    }
    in_use = {
        model.id: {part.revision_id: part.part_id for part in model.standing.in_use}
        for model in summaries
    }
    not_in_use = {
        one for model_id in on_plates for one in on_plates[model_id] - in_use[model_id].keys()
    }
    refs = library.revision_refs(session, sorted(not_in_use)) if not_in_use else {}
    found: dict[UUID, _PartsOnPlates] = {}

    for model in summaries:
        part_ids = {
            revision_id: in_use[model.id].get(revision_id)
            or (refs[revision_id].part_id if revision_id in refs else None)
            for revision_id in on_plates[model.id]
        }
        parts = {part.part_id: _needed_part(part) for part in model.standing.in_use}

        if any(part_id is not None and part_id not in parts for part_id in part_ids.values()):
            parts |= {part.part_id: _any_part(part) for part in library.parts_of(session, model.id)}

        found[model.id] = {
            revision_id: parts[part_id]
            for revision_id, part_id in part_ids.items()
            if part_id in parts
        }

    return found


def _needed_part(part: PartStandingOut) -> _PartOnPlate:
    return _PartOnPlate(part.part_id, part.part_name, part.kind, part.quantity, part.revision_id)


def _any_part(part: PartInfo) -> _PartOnPlate:
    best = part.best_revision

    return _PartOnPlate(
        part.part_id, part.name, part.kind, part.quantity, best.revision_id if best else None
    )


def _needs(
    session: Session, model: ModelSummary, facts: ModelFileFacts, parts: _PartsOnPlates
) -> ModelNeeds:
    # A plate with a revision that isn't in use any more needs a new slice before it is printed.
    current = [plate for plate in facts.plates if not _holds_older_version(plate, parts)]
    needed = {part.part_id for part in model.standing.in_use}
    times: Mapping[UUID, int] = {}
    without_plate = 0

    # A part or a piece that isn't found may be on a plate of which not everything is known.
    if all(plate.contents_known for plate in current):
        times, on_plates = _how_often(current, parts)
        without_plate = len(needed - on_plates)

    plates = [_plate_need(plate, parts, times.get(plate.plate_id, 1)) for plate in current]
    has_no_estimate = all(plate.estimate_state is None for plate in plates)

    if model.is_simple and len(plates) <= 1 and has_no_estimate:
        from_print = _need_from_last_print(session, model, plates[0] if plates else None)

        if from_print is not None:
            plates = [from_print]
            without_plate = 0

    return ModelNeeds(
        model_id=model.id,
        is_demo=model.is_demo,
        has_file=model.standing.has_file,
        plates=tuple(plates),
        parts_without_plate=without_plate,
    )


def _holds_older_version(plate: PlateFacts, parts: _PartsOnPlates) -> bool:
    for content in plate.contents:
        part = parts.get(content.revision_id)

        if part is None or part.revision_in_use is None:
            continue

        if part.revision_in_use != content.revision_id:
            return True

    return False


def _how_often(
    plates: Sequence[PlateFacts], parts: _PartsOnPlates
) -> tuple[Mapping[UUID, int], set[UUID]]:
    """How often each plate is printed for one model, and the parts that then have all pieces.

    A part that is on one plate only sets how often that one is printed. With too few pieces on
    several plates there is more than one way, so nobody can tell. A test print is needed once.

    ASSUMPTION(pieces-on-plates): the plates are repeated as they are sliced now. D1 only says that
    one model must be printable, and not what a set does whose plate holds fewer pieces.
    """
    times = {plate.plate_id: 1 for plate in plates}
    pieces: defaultdict[_PartOnPlate, dict[UUID, int]] = defaultdict(dict)

    for plate in plates:
        for content in plate.contents:
            part = parts.get(content.revision_id)

            if part is not None:
                pieces[part][plate.plate_id] = content.copies

    has_needed = {
        plate_id
        for part, on_plates in pieces.items()
        if part.kind is not PartKind.OPTIONAL
        for plate_id in on_plates
    }

    for part, on_plates in pieces.items():
        if len(on_plates) != 1 or part.kind is PartKind.TEST:
            continue

        [(plate_id, copies)] = on_plates.items()

        # Nobody needs a plate again for more pieces of an optional part.
        if part.kind is PartKind.NEEDED or plate_id not in has_needed:
            times[plate_id] = max(times[plate_id], ceil(part.quantity / copies))

    complete = {
        part.part_id
        for part, on_plates in pieces.items()
        if sum(times[one] * copies for one, copies in on_plates.items()) >= part.quantity
    }

    return times, complete


def _plate_need(plate: PlateFacts, parts: _PartsOnPlates, times: int) -> PlateNeed:
    """Only a plate with nothing but optional parts can be left out."""
    of_model = [part for one in plate.contents if (part := parts.get(one.revision_id)) is not None]
    is_optional = (
        plate.contents_known
        and bool(of_model)
        and all(part.kind is PartKind.OPTIONAL for part in of_model)
    )
    provenance = plate.estimate_provenance
    filaments = _filaments(plate)

    return PlateNeed(
        plate=PlateRef(plate.plate_id, plate.name, plate.slicer_plate_id),
        is_optional=is_optional,
        parts=tuple(PartRef(part.part_id, part.name) for part in of_model),
        filaments=filaments,
        source=_SOURCES.get(provenance, GramsSource.ENTERED)
        if provenance is not None and any(one.grams is not None for one in filaments)
        else None,
        estimate_state=plate.estimate_state,
        waste_missing=plate.waste_missing,
        times=times,
    )


def _filaments(plate: PlateFacts) -> tuple[FilamentNeed, ...]:
    # A filament that is listed with a known 0 g isn't used.
    used = [channel for channel in plate.channels if channel.grams != 0]

    if not used and plate.total_grams is not None:
        return (FilamentNeed(1, None, None, None, plate.total_grams),)

    return tuple(
        FilamentNeed(
            channel=channel.channel,
            material=channel.material,
            colour_name=channel.colour_name,
            colour_hex=channel.colour_hex,
            grams=_only_grams(plate, channel) if len(used) == 1 else channel.grams,
        )
        for channel in used
    )


def _only_grams(plate: PlateFacts, channel: ChannelRequirement) -> Decimal | None:
    """The total of a plate with one filament is what that filament takes. Nobody knows which is
    right when the two differ, so the higher one counts: too little filament ruins a print."""
    known = [grams for grams in (plate.total_grams, channel.grams) if grams is not None]

    return max(known, default=None)


# --- The last Good print --------------------------------------------------------------------------


type _AnyPrint = PrintOut | PrintFact | ImportedPrint


def _need_from_last_print(
    session: Session, model: ModelSummary, plate: PlateNeed | None
) -> PlateNeed | None:
    """What one copy of the model took the last time it came out Good."""
    if len(model.standing.in_use) != 1 or not model.standing.good_prints:
        return None

    part = model.standing.in_use[0]

    if part.revision_id is None:
        return None

    # Grams of more colours are one total, and nobody knows how it is divided.
    if len(model.filaments) > 1:
        return None

    found = _last_good_print(session, model, part.revision_id)

    if found is None or found.grams is None or not found.copies:
        return None

    # What the print was made of, else what the model is made of.
    only = model.filaments[0] if model.filaments else None

    # ASSUMPTION(set-from-print): a model that is a set of 3 takes three times the grams of a piece.
    grams = found.grams / found.copies * part.quantity
    need = FilamentNeed(
        channel=1,
        material=found.material or (only.material if only else None),
        colour_name=imports.colour_name(
            found.colour_name or (only.colour_name if only else None),
            only.colour_hex if only else None,
        ),
        colour_hex=only.colour_hex if only else None,
        grams=grams.quantize(_GRAMS, rounding=ROUND_CEILING),
    )

    return PlateNeed(
        plate=None if plate is None else plate.plate,
        is_optional=False,
        parts=(PartRef(part.part_id, part.part_name),),
        filaments=(need,),
        source=GramsSource.LAST_PRINT,
        estimate_state=None,
    )


def _last_good_print(session: Session, model: ModelSummary, revision_id: UUID) -> _AnyPrint | None:
    """The newest print of the revision in use with the result Good."""
    newest = model.last_print

    if newest is not None and newest.revision_id == revision_id and _is_good(newest):
        return newest

    # Rare: something came after the last Good print. Only the whole story of the model tells.
    # STOPGAP: the library has no question about the last Good prints of several revisions at once.
    context = library.model_context(session, model.id)
    of_revision = [
        revision
        for part in context.parts
        for revision in part.revisions
        if revision.ref.revision_id == revision_id
    ]
    prints: list[_AnyPrint] = []

    for revision in of_revision:
        prints += [one for one in revision.prints if _is_good(one)]
        prints += [one for one in revision.imported_prints if _is_good(one)]

    return max(
        prints,
        # One without a date counts as the oldest.
        key=lambda one: one.finished_at or datetime.min.replace(tzinfo=UTC),
        default=None,
    )


def _is_good(one: _AnyPrint) -> bool:
    return one.outcome is PrintOutcome.SUCCESS and not one.copies_failed


# --- The check ------------------------------------------------------------------------------------


def check_models(
    session: Session, model_ids: Sequence[UUID], *, loaded_only: bool
) -> dict[UUID, MaterialVerdict]:
    """Whether one copy of each model can be printed with what is free on the spools now."""
    needs = list(model_needs(session, model_ids).values())

    return {
        verdict.model_id: verdict
        for verdict in check_needs(session, needs, loaded_only=loaded_only)
    }


def check_needs(
    session: Session, needs: Sequence[ModelNeeds], *, loaded_only: bool
) -> list[MaterialVerdict]:
    """For a request with one question. Others keep one ``SpoolCheck`` for all of them."""
    return SpoolCheck(session).verdicts(needs, loaded_only=loaded_only)


class SpoolCheck:
    """Checks models against the spools, for all questions of one request.

    The spools are read once, and the time limit is for everything together: it starts when this
    is made. When it is up, only the models that were not done yet can't be told.
    """

    def __init__(self, session: Session) -> None:
        self._session = session
        self._stop_at = time.monotonic() + CHECK_ALL_WITHIN_S

    @cached_property
    def _shelf(self) -> _Shelf:
        return _Shelf(self._session)

    def verdicts(self, needs: Sequence[ModelNeeds], *, loaded_only: bool) -> list[MaterialVerdict]:
        """One verdict per question, in the same order.

        Every question is about these spools alone: what one model takes isn't kept from the next.
        """
        if not needs:
            return []

        left_s = max(self._stop_at - time.monotonic(), 0)
        per_model_s = max(left_s / len(needs), _LEAST_PER_MODEL_S)
        verdicts: dict[int, MaterialVerdict] = {}

        # The small ones first, so that a hard one never keeps them waiting.
        for index in sorted(range(len(needs)), key=lambda one: len(needs[one].plates)):
            asked = needs[index]
            now = time.monotonic()

            if now >= self._stop_at:
                verdicts[index] = ran_out(asked)
                continue

            stop_at = min(now + per_model_s, self._stop_at)
            meter = Meter(_STEPS, clock=time.monotonic, stop_at=stop_at)
            on_hand = self._shelf.on_hand(for_sample=asked.is_demo, loaded_only=loaded_only)
            verdicts[index] = judge(asked, on_hand, meter)

        return [verdicts[index] for index in range(len(needs))]


class _Shelf:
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
