"""Public functions of the planner module. Other modules call these, never the tables.

Without a schedule: what a model needs, and whether the spools there are can print one copy of it.
The rule itself is in ``material_check``; here is what it goes by, read once for all models.
"""

import time
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_CEILING, Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.signals import Provenance
from filamentry.imports import service as imports
from filamentry.imports.contracts import ModelFileFacts, PlateFacts
from filamentry.library import service as library
from filamentry.library.contracts import ImportedPrint, PartInfo, PartKind, PrintFact, PrintOutcome
from filamentry.library.schemas import PrintOut
from filamentry.library.schemas_browse import ModelSummary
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
    SourceState,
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

# The page waits 15 s for an answer (D0). The rest of that is for reading the facts.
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
        model.id: _needs(session, model, facts[model.id], parts.get(model.id, _PartsOnPlates()))
        for model in summaries
    }


@dataclass(frozen=True)
class _PartsOnPlates:
    """Of one model: which part each revision on its plates belongs to."""

    by_revision: Mapping[UUID, PartInfo] | None = None  # None: only needed parts, all in use

    def part_of(self, revision_id: UUID) -> PartInfo | None:
        return None if self.by_revision is None else self.by_revision.get(revision_id)


def _parts_on_plates(
    session: Session, summaries: Sequence[ModelSummary], facts: Mapping[UUID, ModelFileFacts]
) -> dict[UUID, _PartsOnPlates]:
    """Asks only about models with something else on a plate than a needed part in use.

    The library has no question about the parts of several models at once, so this is one per such
    model. Most models have one part, and need none.
    """
    others: dict[UUID, set[UUID]] = {}

    for model in summaries:
        in_use = {part.revision_id for part in model.standing.in_use}
        on_plates = {one.revision_id for plate in facts[model.id].plates for one in plate.contents}

        if on_plates - in_use:
            others[model.id] = on_plates

    if not others:
        return {}

    refs = library.revision_refs(session, sorted(set().union(*others.values())))
    found = {}

    for model_id, revision_ids in others.items():
        by_part = {part.part_id: part for part in library.parts_of(session, model_id)}
        found[model_id] = _PartsOnPlates(
            {
                revision_id: by_part[refs[revision_id].part_id]
                for revision_id in revision_ids
                if revision_id in refs and refs[revision_id].part_id in by_part
            }
        )

    return found


def _needs(
    session: Session, model: ModelSummary, facts: ModelFileFacts, parts: _PartsOnPlates
) -> ModelNeeds:
    in_use = {part.revision_id for part in model.standing.in_use if part.revision_id is not None}
    # A plate with a revision that isn't in use any more needs a new slice before it is printed.
    current = [plate for plate in facts.plates if not _holds_older_version(plate, parts)]
    plates = [_plate_need(plate, in_use, parts) for plate in current]

    on_plates = {one.revision_id for plate in current for one in plate.contents}
    # A part that isn't found may be on a plate of which not everything is known.
    is_everything_known = all(plate.contents_known for plate in current)
    without_plate = len(in_use - on_plates) if is_everything_known else 0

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
        part = parts.part_of(content.revision_id)

        if part is None or part.best_revision is None:
            continue

        if part.best_revision.revision_id != content.revision_id:
            return True

    return False


def _plate_need(plate: PlateFacts, in_use: Collection[UUID], parts: _PartsOnPlates) -> PlateNeed:
    """Test prints are needed once. Only a plate with nothing but optional parts can be left out."""
    of_model = [
        part for one in plate.contents if (part := parts.part_of(one.revision_id)) is not None
    ]
    holds_needed = any(one.revision_id in in_use for one in plate.contents)
    is_optional = (
        plate.contents_known
        and not holds_needed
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
            # The total of a plate with one filament is what that filament takes.
            grams=plate.total_grams if channel.grams is None and len(used) == 1 else channel.grams,
        )
        for channel in used
    )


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

    found = _last_good_print(session, model, part.revision_id)

    if found is None or found.grams is None or not found.copies:
        return None

    # What the print was made of, else what the model is made of. Grams of more colours are one
    # total, and nobody knows how it is divided.
    only = model.filaments[0] if len(model.filaments) == 1 else None

    if only is None and len(model.filaments) > 1:
        return None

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
    """One verdict per question, in the same order.

    Every question is about these spools alone: what one model takes isn't kept from the next. When
    the time is up, only the models that were not done yet can't be told.
    """
    if not needs:
        return []

    source = printer.source_state(session)
    shelf = _Shelf(session, source, loaded_only=loaded_only)
    stop_at = time.monotonic() + CHECK_ALL_WITHIN_S
    per_model_s = max(CHECK_ALL_WITHIN_S / len(needs), _LEAST_PER_MODEL_S)
    verdicts: dict[int, MaterialVerdict] = {}

    # The small ones first, so that a hard one never keeps them waiting.
    for index in sorted(range(len(needs)), key=lambda one: len(needs[one].plates)):
        now = time.monotonic()

        if now >= stop_at:
            verdicts[index] = ran_out(needs[index])
            continue

        meter = Meter(_STEPS, clock=time.monotonic, stop_at=min(now + per_model_s, stop_at))
        # Spools don't mix (D0): a sample model uses sample spools while the recorded demo is the
        # source. Every other new print uses the owner's own.
        uses_samples = needs[index].is_demo and source.kind is SourceKind.DEMO
        verdicts[index] = judge(needs[index], shelf.on_hand(samples=uses_samples), meter)

    return [verdicts[index] for index in range(len(needs))]


class _Shelf:
    """The spools of both kinds, with what new plates can get from each."""

    def __init__(self, session: Session, source: SourceState, *, loaded_only: bool) -> None:
        self._loaded_only = loaded_only
        self._stock = spools.list_stock(session)
        self._prints = printer.unsettled_prints(session)
        self._ready: dict[bool, OnHand] = {}
        places = spools.slot_states(session, source.printer_id, source.channels)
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

    def on_hand(self, *, samples: bool) -> OnHand:
        if samples not in self._ready:
            self._ready[samples] = OnHand(
                spools=tuple(
                    self._spool(stock) for stock in self._stock if stock.simulated == samples
                ),
                unknown_slots=self._unknown_slots if self._loaded_only else (),
                loaded_only=self._loaded_only,
            )

        return self._ready[samples]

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
