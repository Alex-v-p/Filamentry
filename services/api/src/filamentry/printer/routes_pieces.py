"""Route for the good pieces of a print that is confirmed already. Only the app's own record."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field

from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep
from filamentry.core.errors import InvalidInputError
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.printer import pieces_later
from filamentry.printer.attempt_routes import view_of
from filamentry.printer.schemas import AttemptReference, AttemptView

router = APIRouter()


class GoodPieces(BaseModel):
    revision_id: UUID
    good: Annotated[int, Field(ge=0, le=10_000)]


class GoodPiecesRequest(BaseModel):
    """How many of each part were good. "Don't know" sends nothing."""

    version: int
    contents: Annotated[list[GoodPieces], Field(min_length=1, max_length=200)]


@router.put("/attempts/{attempt_id}/good-pieces", response_model=AttemptView)
def set_good_pieces(
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
    attempt_id: UUID,
    request: GoodPiecesRequest,
) -> AttemptView:
    good = {one.revision_id: one.good for one in request.contents}

    if len(good) != len(request.contents):
        raise InvalidInputError("The same part is listed twice.", code="duplicate_part")

    def operation() -> AttemptReference:
        done = pieces_later.set_good_copies(session, actor, attempt_id, request.version, good, key)

        return AttemptReference(id=attempt_id, undo_id=done.undo_id)

    reference = run_once(
        session,
        scope=f"printer.good_pieces:{attempt_id}",
        key=key,
        request=request,
        result_type=AttemptReference,
        operation=operation,
    )

    return view_of(session, attempt_id, reference.undo_id)
