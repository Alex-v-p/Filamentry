"""Which plates of a model a file with shapes is about (D3, "Which plate gets the figures")."""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports import new_plate
from filamentry.imports.contracts import PlateContent
from filamentry.imports.known_models import KnownModel
from filamentry.imports.models import Plate
from filamentry.imports.objects import objects_on_plate
from filamentry.imports.parsing.types import ParsedFile, ParsedPlate
from filamentry.imports.values import has_figures, normalised_name, plate_key
from filamentry.library import service as library

# Copies per part. None stands for an object that isn't one of the parts.
type _Contents = Counter[UUID | None]


@dataclass
class PlatePlan:
    parsed: ParsedFile  # only with the plates that join
    plate_map: dict[str, Plate] = field(default_factory=dict)
    new: set[UUID] = field(default_factory=set)


def plan_plates(
    session: Session,
    parsed: ParsedFile,
    model: KnownModel,
    links: Mapping[str, UUID],
    *,
    is_whole_project: bool,
) -> PlatePlan:
    """By contents first, equal plates in the order of their numbers; for the same project then by
    number and name. What is left is a new plate, but a file that only brings a shape makes none.
    """
    refs = library.revision_refs(session, list(set(links.values())))
    part_of = {key: refs[revision_id].part_id for key, revision_id in links.items()}
    free = {
        plate.id: plate
        for plate in session.scalars(
            select(Plate)
            .where(Plate.model_id == model.model_id, Plate.archived_at.is_(None))
            .order_by(Plate.position, Plate.id)
        )
    }
    known = {
        plate.plate_id: _contents_of(session, plate.contents, len(plate.unassigned_objects))
        for plate in model.plates
    }
    plan = PlatePlan(parsed)
    left = []

    for one in parsed.plates:
        wanted = _contents_in(one, part_of)
        same = [plate_id for plate_id in free if known.get(plate_id) == wanted and wanted]
        # Outside the project it came from, more than one that fits means that nobody can tell.
        fits = bool(same) and (is_whole_project or len(same) == 1)

        if fits:
            plan.plate_map[one.slicer_plate_id] = free.pop(_nearest(same, free, one))
        else:
            left.append((one, wanted))

    joining = [one for one in parsed.plates if one.slicer_plate_id in plan.plate_map]

    for one, wanted in left:
        # A plate that goes from two to three rails stays that plate. One with only other parts is
        # another plate that happens to have the same number.
        sharing = [
            plate
            for plate in free.values()
            if not known.get(plate.id) or known[plate.id].keys() & (wanted.keys() - {None})
        ]
        by_number = _same_number(one, sharing) if is_whole_project else None

        if by_number is not None:
            plan.plate_map[one.slicer_plate_id] = free.pop(by_number.id)
        elif set(wanted) <= {None} or not (is_whole_project or has_figures(one)):
            continue
        else:
            plate = _new_plate(session, model.model_id, one, links)
            plan.plate_map[one.slicer_plate_id] = plate
            plan.new.add(plate.id)

        joining.append(one)

    order = [plate.slicer_plate_id for plate in parsed.plates]
    joining.sort(key=lambda one: order.index(one.slicer_plate_id))
    plan.parsed = parsed.model_copy(update={"plates": tuple(joining)})

    return plan


def _contents_of(session: Session, contents: Sequence[PlateContent], unassigned: int) -> _Contents:
    refs = library.revision_refs(session, [one.revision_id for one in contents])
    found: _Contents = Counter()

    for one in contents:
        found[refs[one.revision_id].part_id] += one.copies

    if unassigned:
        found[None] += unassigned

    return found


def _contents_in(plate: ParsedPlate, part_of: Mapping[str, UUID]) -> _Contents:
    found: _Contents = Counter()

    for key, copies in objects_on_plate(plate).items():
        found[part_of.get(key)] += copies

    return found


def _nearest(same: Sequence[UUID], free: Mapping[UUID, Plate], parsed: ParsedPlate) -> UUID:
    """Of equal plates the one with this number, else the first."""
    number = _same_number(parsed, [free[one] for one in same])

    return number.id if number else same[0]


def _same_number(parsed: ParsedPlate, plates: Sequence[Plate]) -> Plate | None:
    by_number = [
        plate
        for plate in plates
        if plate_key(plate.slicer_plate_id) == plate_key(parsed.slicer_plate_id)
    ]

    if by_number:
        return by_number[0]

    if not parsed.name:
        return None

    named = [
        plate for plate in plates if normalised_name(plate.name) == normalised_name(parsed.name)
    ]

    return named[0] if len(named) == 1 else None


def _new_plate(
    session: Session, model_id: UUID, parsed: ParsedPlate, links: Mapping[str, UUID]
) -> Plate:
    copies: Counter[UUID] = Counter()

    for key, number in objects_on_plate(parsed).items():
        if key in links:
            copies[links[key]] += number

    contents = [PlateContent(revision_id, number) for revision_id, number in copies.items()]

    return new_plate.make_plate(
        session, model_id, contents, number=parsed.slicer_plate_id, name=parsed.name
    )
