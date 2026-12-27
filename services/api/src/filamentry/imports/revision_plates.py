"""The plates that print one revision, with their figures and what they need together (D2, G4)."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.colours import colour_name
from filamentry.core.errors import NotFoundError
from filamentry.imports import queries
from filamentry.imports.contracts import (
    ChannelRequirement,
    EstimateState,
    PlateContent,
    PlateRequirement,
    PrintChoice,
)
from filamentry.imports.figure_schemas import (
    FigureSetOut,
    PlateProjectOut,
    ProjectQuestionOut,
    SliceFirstOut,
)
from filamentry.imports.models import Plate
from filamentry.imports.plate_view import PlateFigures, figures_of, is_current
from filamentry.imports.schemas import PlateContentModel
from filamentry.imports.schemas_model_page import (
    ColourGrams,
    FiguresTotal,
    ModelPlateFiguresOut,
    PlateFiguresOut,
    RevisionPlatesOut,
    TotalKind,
)
from filamentry.library import service as library


@dataclass(frozen=True)
class RevisionPlate:
    plate: PlateRequirement
    contents: tuple[PlateContent, ...]
    figures: PlateFigures


@dataclass(frozen=True)
class RevisionPlates:
    revision_id: UUID
    model_id: UUID
    is_in_use: bool
    plates: tuple[RevisionPlate, ...]


def revision_plates(session: Session, revision_id: UUID) -> RevisionPlates:
    """In slicer order. For a revision that isn't in use: the plates of its part, each compared as
    if they printed this revision."""
    ref = library.revision_refs(session, [revision_id]).get(revision_id)

    if ref is None or ref.is_deleted:
        raise NotFoundError("This revision does not exist.")

    parts = library.parts_of(session, ref.model_id)
    part = next((one for one in parts if one.part_id == ref.part_id), None)
    in_use = part.best_revision.revision_id if part and part.best_revision else None
    is_in_use = in_use == revision_id
    of_model = queries.load_requirements(session, Plate.model_id == ref.model_id)
    # With one part a plate that doesn't say what is on it can only be of that part.
    printing_it = [
        plate
        for plate in of_model
        if any(one.revision_id == in_use for one in plate.contents)
        or (len(parts) == 1 and not plate.contents)
    ]
    choices = {plate.plate_id: PrintChoice(revision_ids=(revision_id,)) for plate in printing_it}
    figures = figures_of(
        session, [plate.plate_id for plate in printing_it], None if is_in_use else choices
    )

    return RevisionPlates(
        revision_id=revision_id,
        model_id=ref.model_id,
        is_in_use=is_in_use,
        plates=tuple(
            RevisionPlate(
                plate=plate,
                contents=tuple(
                    replace(one, revision_id=revision_id) if one.revision_id == in_use else one
                    for one in plate.contents
                ),
                figures=figures[plate.plate_id],
            )
            for plate in printing_it
        ),
    )


# --- Together -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Known:
    """What counts of the figures of one plate."""

    grams: Decimal | None  # all that is known, added up
    is_complete: bool
    channels: tuple[ChannelRequirement, ...]
    misses_waste: bool
    duration_s: int | None


_NOTHING = _Known(None, False, (), False, None)


def _known_of(figures: PlateFigures) -> _Known:
    shown = figures.shown

    if shown is None or not (is_current(shown) or shown.verdict.state is EstimateState.INCOMPLETE):
        return _NOTHING

    channels = tuple(one for one in shown.channels if one.channel not in shown.not_used)
    grams = [one.grams for one in channels]
    known = [one for one in grams if one is not None]
    total = shown.total_grams

    # A conflict between two totals leaves the grams unknown; the time can still be known.
    return _Known(
        grams=total if total is not None else (sum(known, Decimal(0)) or None),
        is_complete=total is not None or (bool(known) and len(known) == len(grams)),
        channels=channels,
        misses_waste=shown.colour_change_waste is not None,
        duration_s=shown.duration_s,
    )


def total_of(plates: Sequence[RevisionPlate]) -> FiguresTotal:
    """Figures that don't count are unknown here, and unknown is never added up as 0."""
    known = [_known_of(one.figures) for one in plates]
    grams = [one.grams for one in known if one.grams is not None]
    times = [one.duration_s for one in known if one.duration_s is not None]
    missing = sum(not one.is_complete for one in known)

    if not grams:
        kind = TotalKind.UNKNOWN
    elif any(one.misses_waste for one in known):
        kind = TotalKind.PER_COLOUR
    else:
        kind = TotalKind.AT_LEAST if missing else TotalKind.KNOWN

    is_added_up = kind in (TotalKind.KNOWN, TotalKind.AT_LEAST)

    return FiguresTotal(
        kind=kind,
        grams=sum(grams, Decimal(0)) if is_added_up else None,
        per_colour=_per_colour(known) if kind is TotalKind.PER_COLOUR else [],
        plates_without_grams=missing,
        duration_s=sum(times) if times else None,
        plates_without_time=len(known) - len(times),
    )


def _per_colour(known: Sequence[_Known]) -> list[ColourGrams]:
    """The same filament on several plates is one amount. One unknown amount makes it unknown."""
    found: dict[tuple[str, str], ColourGrams] = {}

    for channel in (channel for one in known for channel in one.channels):
        # A known 0 g isn't used.
        if channel.grams == 0:
            continue

        name = colour_name(channel.colour_name, channel.colour_hex)
        key = ((channel.material or "").casefold(), (name or "").casefold())
        before = found.get(key)
        grams = channel.grams

        if before is not None:
            grams = None if before.grams is None or grams is None else before.grams + grams

        found[key] = ColourGrams(
            material=channel.material,
            colour_name=name,
            colour_hex=channel.colour_hex,
            grams=grams,
        )

    return list(found.values())


# --- For the page ---------------------------------------------------------------------------------


def revision_plates_out(session: Session, revision_id: UUID) -> RevisionPlatesOut:
    found = revision_plates(session, revision_id)

    return RevisionPlatesOut(
        revision_id=revision_id,
        is_in_use=found.is_in_use,
        plates=[_plate_out(one) for one in found.plates],
        total=total_of(found.plates),
    )


def model_plate_figures_out(session: Session, model_id: UUID) -> ModelPlateFiguresOut:
    """Each plate as it is now, whatever parts are on it."""
    of_model = queries.load_requirements(session, Plate.model_id == model_id)
    figures = figures_of(session, [plate.plate_id for plate in of_model], None)
    plates = [
        RevisionPlate(plate, tuple(plate.contents), figures[plate.plate_id]) for plate in of_model
    ]

    return ModelPlateFiguresOut(plates=[_plate_out(one) for one in plates], total=total_of(plates))


def _plate_out(one: RevisionPlate) -> PlateFiguresOut:
    plate = one.plate
    shown = one.figures.shown

    return PlateFiguresOut(
        plate_id=plate.plate_id,
        name=plate.name,
        number=plate.slicer_plate_id,
        contents=[PlateContentModel.model_validate(content) for content in one.contents],
        contents_known=plate.contents_known,
        unassigned_objects=list(plate.unassigned_objects),
        figures=None if shown is None else FigureSetOut.model_validate(shown),
        beside=[FigureSetOut.model_validate(other) for other in one.figures.beside],
        project=None if plate.project is None else PlateProjectOut.model_validate(plate.project),
        slice_first=(
            None if plate.slice_first is None else SliceFirstOut.model_validate(plate.slice_first)
        ),
        project_questions=[
            ProjectQuestionOut.model_validate(question) for question in plate.project_questions
        ],
    )
