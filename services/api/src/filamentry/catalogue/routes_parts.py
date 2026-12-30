"""Routes for editing the parts of a model and what is on its plates."""

from collections.abc import Callable
from uuid import UUID

from fastapi import APIRouter

from filamentry.auth.dependencies import OwnerDep
from filamentry.catalogue import part_actions
from filamentry.catalogue.part_actions import PartsChange
from filamentry.catalogue.schemas_parts import (
    ContentsSaidOut,
    MergeIn,
    NamedPieceIn,
    PartsEditIn,
    PlateContentsSaidIn,
    PrintToCountOut,
)
from filamentry.core.database import SessionDep
from filamentry.core.errors import InvalidInputError
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.library import service as library
from filamentry.library.schemas import Done
from filamentry.printer.pieces_later import FilledContents

router = APIRouter()


def _done(change: Callable[[], PartsChange]) -> Callable[[], Done]:
    def operation() -> Done:
        changed = change()

        return Done(id=changed.model_id, event_id=changed.event_id)

    return operation


@router.put("/models/{model_id}/parts")
def save_parts(
    session: SessionDep, actor: OwnerDep, model_id: UUID, body: PartsEditIn, key: IdempotencyKey
) -> Done:
    """ "Save parts". 409 `different_shapes` or `shape_unknown` when two can't be merged."""
    edits = [
        library.PartEdit(
            part_id=one.id,
            version=one.version,
            name=one.name,
            quantity=one.quantity,
            kind=one.kind,
            is_removed=one.is_removed,
            merge_into_id=one.merge_into_id,
        )
        for one in body.parts
    ]

    return run_once(
        session,
        scope=f"catalogue.save_parts:{model_id}",
        key=key,
        request=body,
        result_type=Done,
        operation=_done(lambda: part_actions.save_parts(session, actor, model_id, edits)),
    )


@router.post("/parts/{part_id}/merge")
def merge_parts(
    session: SessionDep, actor: OwnerDep, part_id: UUID, body: MergeIn, key: IdempotencyKey
) -> Done:
    """Only parts with the same shape. Answers with the model."""
    return run_once(
        session,
        scope=f"catalogue.merge_parts:{part_id}",
        key=key,
        request=body,
        result_type=Done,
        operation=_done(lambda: part_actions.merge(session, actor, part_id, body.into_part_id)),
    )


@router.post("/parts/{part_id}/split")
def split_part(session: SessionDep, actor: OwnerDep, part_id: UUID, key: IdempotencyKey) -> Done:
    """One part per plate. 409 `already_printed`, `one_plate` or `same_object` when it can't be."""
    return run_once(
        session,
        scope=f"catalogue.split_part:{part_id}",
        key=key,
        request={},
        result_type=Done,
        operation=_done(lambda: part_actions.split(session, actor, part_id)),
    )


@router.put("/plates/{plate_id}/contents")
def say_plate_contents(
    session: SessionDep,
    actor: OwnerDep,
    plate_id: UUID,
    body: PlateContentsSaidIn,
    key: IdempotencyKey,
) -> ContentsSaidOut:
    """Also for a plate from a file. Its prints with unknown contents get them too."""
    parts = {one.part_id: one.copies for one in body.contents if one.part_id}
    lines = {one.revision_id: one.copies for one in body.contents if one.revision_id}

    if len(parts) + len(lines) != len(body.contents):
        raise InvalidInputError("The same part is listed twice.", code="duplicate_part")

    def operation() -> ContentsSaidOut:
        said = part_actions.say_contents(
            session,
            actor,
            plate_id,
            body.version,
            parts,
            lines,
            dismiss_unassigned=body.dismiss_unassigned,
        )

        return _said(said.prints, said.event_id)

    return run_once(
        session,
        scope=f"catalogue.plate_contents:{plate_id}",
        key=key,
        request=body
        if body.dismiss_unassigned
        else body.model_dump(mode="json", exclude={"dismiss_unassigned"}),
        result_type=ContentsSaidOut,
        operation=operation,
    )


@router.post("/plates/{plate_id}/named-piece")
def add_named_piece(
    session: SessionDep, actor: OwnerDep, plate_id: UUID, body: NamedPieceIn, key: IdempotencyKey
) -> ContentsSaidOut:
    """After a piece on the plate got its part: the prints from before that held it too."""
    return run_once(
        session,
        scope=f"catalogue.named_piece:{plate_id}",
        key=key,
        request=body,
        result_type=ContentsSaidOut,
        operation=lambda: _said(
            part_actions.piece_named(session, actor, plate_id, body.revision_id, body.copies)
        ),
    )


def _said(prints: FilledContents, event_id: UUID | None = None) -> ContentsSaidOut:
    return ContentsSaidOut(
        event_id=event_id,
        prints_undo_id=prints.undo_id,
        still_unknown=list(prints.still_unknown),
        to_count=[
            PrintToCountOut.model_validate(one, from_attributes=True) for one in prints.to_count
        ],
    )
