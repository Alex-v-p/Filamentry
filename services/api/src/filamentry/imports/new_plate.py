"""A plate that no file numbers: the one of a plain STL, or a further plate of a model."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.imports import figure_catch_up, plates
from filamentry.imports.contracts import PlateContent
from filamentry.imports.models import Plate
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
