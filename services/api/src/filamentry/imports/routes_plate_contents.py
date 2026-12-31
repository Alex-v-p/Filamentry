"""Routes about what is on a plate: pieces nobody recognised, and the plate of a file to take."""

from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel

from filamentry.core.database import SessionDep
from filamentry.core.errors import InvalidInputError, NotFoundError
from filamentry.core.quantities import Grams, Seconds
from filamentry.imports import new_plate, object_hints
from filamentry.imports.models import ImportRecord, ModelDraft
from filamentry.imports.object_hints import HintReason, Side
from filamentry.imports.pairing import parsed_of
from filamentry.imports.schemas_adding import Copies, PlateCopiesIn

router = APIRouter()


class ObjectHintOut(BaseModel):
    """ "Looks like Drive rail but is 2 mm longer". Codes and values only."""

    object_key: str
    name: str
    copies: int
    part_id: UUID | None
    reason: HintReason | None
    side: Side | None
    difference_mm: Decimal | None  # below 0: this piece is smaller


class PlateInFileChannelOut(BaseModel):
    channel: int
    material: str | None
    colour_hex: str | None
    grams: Grams | None


class PlateInFileOut(BaseModel):
    number: str
    name: str | None
    total_grams: Grams | None
    duration_s: Seconds | None
    channels: list[PlateInFileChannelOut]


class WhichPlateOut(BaseModel):
    """``only`` null: ask "Which plate in this file has 3 × Drive rail?", with nothing chosen."""

    choices: list[PlateInFileOut]
    only: str | None
    # "No plate in this file has exactly that."
    none_matches: bool


@router.get("/plates/{plate_id}/object-hints")
def list_object_hints(session: SessionDep, plate_id: UUID) -> list[ObjectHintOut]:
    """What the pieces on this plate look like that are no part yet."""
    return [
        ObjectHintOut.model_validate(one, from_attributes=True)
        for one in object_hints.hints_for(session, plate_id)
    ]


@router.get("/records/{record_id}/which-plate")
def which_plate_in_file(
    session: SessionDep,
    record_id: UUID,
    part_id: Annotated[list[UUID], Query(max_length=200)],
    copies: Annotated[list[Copies], Query(max_length=200)],
) -> WhichPlateOut:
    """Which plate of a file a new plate can take its figures from. What is on the new plate: every
    ``part_id`` with its ``copies``, in the same order."""
    if len(part_id) != len(copies):
        raise InvalidInputError("Give the copies of every part.")

    on_plate = [
        PlateCopiesIn(part_id=one, copies=number)
        for one, number in zip(part_id, copies, strict=True)
    ]
    record = session.get(ImportRecord, record_id)
    parsed = None if record is None else parsed_of(record)
    model_id = None if record is None else _model_of(session, record)

    if parsed is None or model_id is None or not parsed.plates:
        raise NotFoundError("This file has no plates.")

    contents = new_plate.contents_of_answer(session, model_id, on_plate)
    found = new_plate.plates_in_file(session, model_id, parsed, contents)

    return WhichPlateOut.model_validate(found, from_attributes=True)


def _model_of(session: SessionDep, record: ImportRecord) -> UUID | None:
    if record.model_draft_id is not None:
        draft = session.get(ModelDraft, record.model_draft_id)

        return None if draft is None else draft.model_id

    return record.model_id
