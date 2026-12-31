"""A plate that no file numbers: the one of a plain STL, or a further plate of a model."""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.imports import figure_catch_up, placed_shapes, plates
from filamentry.imports.contracts import PlateContent
from filamentry.imports.grouping import name_key
from filamentry.imports.known_parts import linked_objects
from filamentry.imports.models import Plate
from filamentry.imports.objects import objects_on_plate
from filamentry.imports.parsing.types import ParsedChannel, ParsedFile, ParsedPlate
from filamentry.imports.schemas_adding import PlateCopiesIn
from filamentry.imports.values import plate_key
from filamentry.library import service as library


def make_plate(
    session: Session,
    model_id: UUID,
    contents: Sequence[PlateContent],
    *,
    number: str | None = None,
    name: str | None = None,
) -> Plate:
    """Its number is the one given when that is free, else the next free one."""
    taken = {
        plate_key(one)
        for one in session.scalars(
            select(Plate.slicer_plate_id).where(
                Plate.model_id == model_id, Plate.archived_at.is_(None)
            )
        )
    }

    if number is None or plate_key(number) in taken:
        number = str(max((int(one) for one in taken if one.isdigit()), default=0) + 1)

    plate = Plate(
        project_id=None,
        model_id=model_id,
        slicer_plate_id=number,
        position=plates.next_position(session, model_id),
        name=name or f"Plate {number}",
        objects={},
        unassigned_objects=[],
    )
    session.add(plate)
    session.flush()
    plates.set_contents(session, plate.id, contents)
    figure_catch_up.catch_up(session, [plate.id])

    return plate


def find_plate(session: Session, model_id: UUID, plate_id: UUID) -> Plate:
    plate = session.get(Plate, plate_id)

    if plate is None or plate.model_id != model_id or plate.archived_at is not None:
        raise ConflictError("This plate is gone. Choose another one.", code="plate_gone")

    return plate


def needs_contents(session: Session, model_id: UUID) -> bool:
    """With one part a new plate holds one copy of it. With more, the owner says what is on it."""
    return len(library.parts_of(session, model_id)) > 1


def contents_of_answer(
    session: Session, model_id: UUID, answer: Sequence[PlateCopiesIn]
) -> list[PlateContent]:
    parts = {part.part_id: part for part in library.parts_of(session, model_id)}

    if not answer and len(parts) == 1:
        [only] = parts.values()

        return [PlateContent(only.best_revision.revision_id, 1)] if only.best_revision else []

    if any(one.part_id not in parts for one in answer):
        raise InvalidInputError("One of these parts is not a part of this model.")

    contents = []

    for one in answer:
        revision = parts[one.part_id].best_revision

        if one.copies and revision is None:
            raise ConflictError("This part has no revision to print yet.", code="no_revision")

        if one.copies and revision is not None:
            contents.append(PlateContent(revision.revision_id, one.copies))

    if not contents:
        raise InvalidInputError("Put at least one copy on the plate.")

    return contents


# --- "Which plate in this file has 3 × Drive rail?" -----------------------------------------------


@dataclass(frozen=True)
class PlateInFile:
    """One plate of a file, to choose from. Unknown grams or time are None."""

    number: str
    name: str | None
    total_grams: Decimal | None
    duration_s: int | None
    channels: tuple[ParsedChannel, ...]


@dataclass(frozen=True)
class PlatesInFile:
    choices: tuple[PlateInFile, ...]
    # The number of the one plate with exactly these parts in these numbers. None: the owner has
    # to say which one it is, or that he doesn't know.
    only: str | None
    # The file says what is on its plates, and none of them has exactly this.
    none_matches: bool


def plates_in_file(
    session: Session, model_id: UUID, parsed: ParsedFile, contents: Sequence[PlateContent]
) -> PlatesInFile:
    """Which plate of the file the figures of a new plate with these contents can come from. However
    it is found, its figures are compared with the new plate afterwards (I334)."""
    with_figures = [one for one in parsed.plates if one.has_slice or one.channels] or [
        *parsed.plates
    ]
    choices = tuple(_in_file(one) for one in with_figures)

    # A file with one plate has nothing to ask: it is that one.
    if len(with_figures) == 1:
        return PlatesInFile(choices, choices[0].number, none_matches=False)

    refs = library.revision_refs(session, [one.revision_id for one in contents])
    wanted: Counter[UUID | None] = Counter()

    for one in contents:
        wanted[refs[one.revision_id].part_id] += one.copies

    part_of = _parts_of_objects(session, model_id, parsed)
    on_plates = [_parts_on(one, part_of) for one in with_figures]
    matching = [
        choice.number for choice, held in zip(choices, on_plates, strict=True) if held == wanted
    ]
    names_parts = all(on_plates)

    return PlatesInFile(
        choices,
        matching[0] if len(matching) == 1 else None,
        none_matches=names_parts and not matching,
    )


def _in_file(plate: ParsedPlate) -> PlateInFile:
    return PlateInFile(
        plate.slicer_plate_id, plate.name, plate.total_grams, plate.duration_s, plate.channels
    )


def _parts_on(plate: ParsedPlate, part_of: Mapping[str, UUID]) -> Counter[UUID | None]:
    """None counts the objects that are no part of the model."""
    held: Counter[UUID | None] = Counter()

    for key, copies in objects_on_plate(plate).items():
        held[part_of.get(key)] += copies

    return held


def _parts_of_objects(session: Session, model_id: UUID, parsed: ParsedFile) -> dict[str, UUID]:
    """By shape, else by name. An object with the name of a part and another shape is no copy."""
    parts = [part for part in library.parts_of(session, model_id) if part.best_revision]
    part_of_revision = {
        part.best_revision.revision_id: part.part_id for part in parts if part.best_revision
    }
    part_of_shape: dict[str, UUID] = {}
    parts_with_shape = set()

    for revision_id, shape in placed_shapes.shape_keys(session, part_of_revision.keys()).items():
        parts_with_shape.add(part_of_revision[revision_id])
        part_of_shape |= dict.fromkeys(shape, part_of_revision[revision_id])

    by_name = {name_key(part.name): part.part_id for part in parts if part.name}
    rows = linked_objects(session, model_id)
    refs = library.revision_refs(session, [row.revision_id for row in rows if row.revision_id])
    by_name |= {
        name_key(row.name): refs[row.revision_id].part_id
        for row in rows
        if row.revision_id in refs and refs[row.revision_id].part_id in part_of_revision.values()
    }
    described = {one.key: one for one in parsed.objects}
    known_as = placed_shapes.under_known_names(
        session, [one.fingerprint for one in parsed.objects if one.fingerprint]
    )
    keys = {key for plate in parsed.plates for key in objects_on_plate(plate)}
    found = {}

    for key in keys:
        entry = described.get(key)
        fingerprint = entry.fingerprint if entry else None
        part_id = by_name.get(name_key((entry.name if entry else None) or key))

        if fingerprint is not None:
            by_shape = part_of_shape.get(known_as[fingerprint])
            # The name only counts for a part of which nobody knows the shape.
            part_id = by_shape or (None if part_id in parts_with_shape else part_id)

        if part_id is not None:
            found[key] = part_id

    return found
