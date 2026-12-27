"""Routes for the colours and the matching group of parts, and for the picture of a model."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field

from filamentry.activity.contracts import OWNER
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.core.text import StorableText
from filamentry.library import part_colours
from filamentry.library.contracts import Filament
from filamentry.library.schemas import Done

router = APIRouter()

FilamentName = Annotated[StorableText, Field(min_length=1, max_length=100)]


class ColourIn(BaseModel):
    """Without ``colour_name``: any colour of this material."""

    material: FilamentName | None = None
    colour_name: FilamentName | None = None
    colour_hex: Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")] | None = None


Colours = Annotated[list[ColourIn], Field(min_length=1, max_length=64)]


class PartColoursIn(BaseModel):
    version: int
    # Null: not set, so the colours of the slicer files count.
    colours: Colours | None


class MatchingGroupIn(BaseModel):
    """Every part that must look the same. An empty list ends the group."""

    part_ids: Annotated[list[UUID], Field(max_length=1000)]
    # Left out: the parts keep their own colours.
    colours: Colours | None = None


class CoverIn(BaseModel):
    # Null: the picture that the app makes.
    model_file_id: UUID | None


def _filaments(colours: list[ColourIn] | None) -> list[Filament] | None:
    return None if colours is None else [Filament(**one.model_dump()) for one in colours]


@router.put("/parts/{part_id}/colours")
def set_part_colours(
    session: SessionDep, part_id: UUID, body: PartColoursIn, key: IdempotencyKey
) -> Done:
    """In a group that must look the same, all parts of it get these colours."""

    def operation() -> Done:
        event_id = part_colours.set_colours(
            session, OWNER, part_id, _filaments(body.colours), body.version
        )

        return Done(id=part_id, event_id=event_id)

    return run_once(
        session,
        scope=f"library.part_colours:{part_id}",
        key=key,
        request=body,
        result_type=Done,
        operation=operation,
    )


@router.put("/models/{model_id}/matching-group")
def set_matching_group(
    session: SessionDep, model_id: UUID, body: MatchingGroupIn, key: IdempotencyKey
) -> Done:
    def operation() -> Done:
        event_id = part_colours.set_matching_group(
            session,
            OWNER,
            model_id,
            body.part_ids,
            _filaments(body.colours),
            changes_colours="colours" in body.model_fields_set,
        )

        return Done(id=model_id, event_id=event_id)

    return run_once(
        session,
        scope=f"library.matching_group:{model_id}",
        key=key,
        # Leaving the colours out isn't the same as setting them to nothing.
        request=body.model_dump(mode="json", exclude_unset=True),
        result_type=Done,
        operation=operation,
    )


@router.put("/models/{model_id}/cover")
def set_cover(session: SessionDep, model_id: UUID, body: CoverIn, key: IdempotencyKey) -> Done:
    def operation() -> Done:
        event_id = part_colours.set_cover(session, OWNER, model_id, body.model_file_id)

        return Done(id=model_id, event_id=event_id)

    return run_once(
        session,
        scope=f"library.cover:{model_id}",
        key=key,
        request=body,
        result_type=Done,
        operation=operation,
    )
