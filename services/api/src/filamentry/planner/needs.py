"""What the models need: their plates with the revisions in use, and the grams of each."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal
from math import ceil
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.signals import Provenance
from filamentry.imports import service as imports
from filamentry.imports.contracts import (
    MIN_PRINT_ESTIMATE_S,
    ChannelRequirement,
    ModelFileFacts,
    PlateFacts,
)
from filamentry.library import service as library
from filamentry.library.contracts import PartInfo, PartKind
from filamentry.library.schemas import PrintOut
from filamentry.library.schemas_browse import ModelSummary, PartStandingOut
from filamentry.planner.contracts import (
    FilamentNeed,
    GramsSource,
    ModelNeeds,
    PartRef,
    PlateNeed,
    PlateRef,
    ShortPart,
)

_GRAMS = Decimal("0.001")
_SOURCES = {
    Provenance.SLICER: GramsSource.SLICER,
    # Grams of any other origin were entered or accepted by the owner.
    Provenance.MANUAL: GramsSource.ENTERED,
}


def model_needs(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, ModelNeeds]:
    """The plates with the revisions in use, and their filament. Models that are gone are left out.

    Grams come from the estimate of a plate; a model with one part and no estimate goes by its last
    Good print.
    """
    summaries = library.model_summaries(session, model_ids)
    facts = imports.model_facts(session, [model.id for model in summaries])
    parts = _parts_on_plates(session, summaries, facts)
    last_prints = _last_good_prints(session, summaries)

    return {
        model.id: _needs(model, facts[model.id], parts[model.id], last_prints.get(model.id))
        for model in summaries
    }


@dataclass(frozen=True)
class _PartOnPlate:
    """The part that a revision on a plate belongs to."""

    part_id: UUID
    name: str | None
    kind: PartKind
    quantity: int
    revision_in_use: UUID | None  # None: every revision of the part is archived


# By the revision on the plate. One of which the part isn't known is left out.
type _PartsOnPlates = Mapping[UUID, _PartOnPlate]


def _parts_on_plates(
    session: Session, summaries: Sequence[ModelSummary], facts: Mapping[UUID, ModelFileFacts]
) -> dict[UUID, _PartsOnPlates]:
    """Per model, which part each revision on its plates belongs to."""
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
    part_ids = {
        model_id: {
            revision_id: in_use[model_id].get(revision_id)
            or (refs[revision_id].part_id if revision_id in refs else None)
            for revision_id in revision_ids
        }
        for model_id, revision_ids in on_plates.items()
    }
    parts = {
        model.id: {part.part_id: _needed_part(part) for part in model.standing.in_use}
        for model in summaries
    }

    # The summary only has the needed parts. A plate can also hold a test or an optional one.
    with_other_parts = [
        model_id
        for model_id, of_model in part_ids.items()
        if any(one is not None and one not in parts[model_id] for one in of_model.values())
    ]

    if with_other_parts:
        for model_id, infos in library.parts_of_models(session, with_other_parts).items():
            parts[model_id] |= {part.part_id: _any_part(part) for part in infos}

    return {
        model_id: {
            revision_id: parts[model_id][part_id]
            for revision_id, part_id in of_model.items()
            if part_id in parts[model_id]
        }
        for model_id, of_model in part_ids.items()
    }


def _needed_part(part: PartStandingOut) -> _PartOnPlate:
    return _PartOnPlate(part.part_id, part.part_name, part.kind, part.quantity, part.revision_id)


def _any_part(part: PartInfo) -> _PartOnPlate:
    best = part.best_revision

    return _PartOnPlate(
        part.part_id, part.name, part.kind, part.quantity, best.revision_id if best else None
    )


def _needs(
    model: ModelSummary,
    facts: ModelFileFacts,
    parts: _PartsOnPlates,
    last_print: PrintOut | None,
) -> ModelNeeds:
    # A plate with a revision that isn't in use any more needs a new slice before it is printed.
    current = [plate for plate in facts.plates if not _holds_unused_revision(plate, parts)]
    times, held = _how_often(current, parts)
    needed = model.standing.in_use
    missing = [part for part in needed if held.get(part.part_id, 0) < part.quantity]
    short_parts = tuple(
        ShortPart(
            part_id=part.part_id,
            name=None if model.is_simple else part.part_name,
            pieces_held=held[part.part_id],
            pieces_needed=part.quantity,
        )
        for part in missing
        if part.part_id in held
    )
    without_plate = len(missing)
    not_counted = sum(part.quantity - held.get(part.part_id, 0) for part in missing)
    plates = [_plate_need(plate, parts, times[plate.plate_id]) for plate in current]
    has_no_estimate = all(plate.estimate_state is None for plate in plates)

    if model.is_simple and len(plates) <= 1 and has_no_estimate:
        from_print = _need_from_last_print(model, last_print)

        if from_print is not None:
            # The grams of the print are those of all pieces.
            plates = [from_print]
            short_parts = ()
            without_plate = 0
            not_counted = 0

    return ModelNeeds(
        model_id=model.id,
        is_demo=model.is_demo,
        has_file=model.standing.has_file,
        plates=tuple(plates),
        parts_without_plate=without_plate,
        short_parts=short_parts,
        pieces_not_counted=not_counted,
    )


def _holds_unused_revision(plate: PlateFacts, parts: _PartsOnPlates) -> bool:
    """Whether a part is on the plate in a revision that isn't its one in use.

    Also when the part has none in use, because all its revisions are archived. A revision of which
    the part isn't known says nothing.
    """
    of_known_parts = [one.revision_id for one in plate.contents if one.revision_id in parts]

    return any(parts[one].revision_in_use != one for one in of_known_parts)


def _how_often(
    plates: Sequence[PlateFacts], parts: _PartsOnPlates
) -> tuple[Mapping[UUID, int], Mapping[UUID, int]]:
    """How often each plate is printed for one model, and how many pieces of each part that gives.

    A part that is on one plate only sets how often that one is printed, and a plate with several
    parts follows the part that needs it most. With too few pieces on several plates there is more
    than one way, so nobody can tell. A test print is needed once.

    When not everything on a plate is known, a missing part or piece may be there. Nobody knows, so
    no plate is repeated for it. A part that is on no plate is left out of the pieces.
    """
    times = {plate.plate_id: 1 for plate in plates}
    pieces: defaultdict[_PartOnPlate, dict[UUID, int]] = defaultdict(dict)

    for plate in plates:
        for content in plate.contents:
            part = parts.get(content.revision_id)

            if part is not None:
                pieces[part][plate.plate_id] = content.copies

    of_unknown_contents = {plate.plate_id for plate in plates if not plate.contents_known}
    has_needed = of_unknown_contents | {
        plate_id
        for part, on_plates in pieces.items()
        if part.kind is not PartKind.OPTIONAL
        for plate_id in on_plates
    }

    for part, on_plates in pieces.items():
        if len(on_plates) != 1 or part.kind is PartKind.TEST:
            continue

        [(plate_id, copies)] = on_plates.items()

        if part.kind is PartKind.NEEDED:
            is_repeated = not of_unknown_contents
        else:
            # Nobody needs a plate again for more pieces of an optional part.
            is_repeated = plate_id not in has_needed

        if is_repeated:
            times[plate_id] = max(times[plate_id], ceil(part.quantity / copies))

    held = {
        part.part_id: sum(times[one] * copies for one, copies in on_plates.items())
        for part, on_plates in pieces.items()
    }

    return times, held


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


def _last_good_prints(session: Session, summaries: Sequence[ModelSummary]) -> dict[UUID, PrintOut]:
    """Per simple model the newest Good print of its revision in use."""
    in_use = {
        model.id: model.standing.in_use[0].revision_id
        for model in summaries
        if model.is_simple and model.standing.in_use and model.standing.good_prints
    }
    revision_ids = [one for one in in_use.values() if one is not None]
    prints = library.last_good_prints(session, revision_ids) if revision_ids else {}

    return {
        model_id: prints[revision_id]
        for model_id, revision_id in in_use.items()
        if revision_id in prints
    }


def _need_from_last_print(model: ModelSummary, found: PrintOut | None) -> PlateNeed | None:
    """What one copy of the model took the last time it came out Good."""
    if found is None or found.grams is None or not found.copies:
        return None

    if found.duration_s is not None and found.duration_s < MIN_PRINT_ESTIMATE_S:
        return None

    # Grams of more colours are one total, and nobody knows how it is divided.
    if len(model.filaments) > 1:
        return None

    [part] = model.standing.in_use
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

    # No plate, also when the file has one: it has no estimate, so a verdict that names it would
    # ask the owner for a colour or material that there is nothing to add to.
    return PlateNeed(
        plate=None,
        is_optional=False,
        parts=(PartRef(part.part_id, part.part_name),),
        filaments=(need,),
        source=GramsSource.LAST_PRINT,
        estimate_state=None,
    )
