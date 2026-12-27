"""Routes for the prints of one model. They read; nothing reaches a printer.

``catalogue/routes.py`` includes this router, because it belongs to the page of a model.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from filamentry.core.database import SessionDep
from filamentry.core.pagination import Limit, Offset
from filamentry.printer.model_history import (
    HistoryFilter,
    HistoryResult,
    ModelHistory,
    PossiblePrints,
    model_history,
    prints_that_may_be,
)

router = APIRouter(prefix="/printer", tags=["printer"])

Text = Annotated[str | None, Query(max_length=60)]


@router.get("/models/{model_id}/prints")
def list_model_prints(
    session: SessionDep,
    model_id: UUID,
    revision_id: Annotated[list[UUID] | None, Query(max_length=500)] = None,
    is_revision_unknown: bool = False,
    result: HistoryResult | None = None,
    material: Text = None,
    colour_name: Text = None,
    year: Annotated[int | None, Query(ge=1970, le=9999)] = None,
    plate_id: UUID | None = None,
    limit: Limit = 24,
    offset: Offset = 0,
) -> ModelHistory:
    """The confirmed prints, the newest first, with counts and totals of what is chosen."""
    wanted = HistoryFilter(
        revision_ids=tuple(revision_id or ()),
        is_revision_unknown=is_revision_unknown,
        result=result,
        material=material,
        colour_name=colour_name,
        year=year,
        plate_id=plate_id,
    )

    return model_history(session, model_id, wanted, limit=limit, offset=offset)


@router.get("/models/{model_id}/possible-prints")
def list_possible_prints(session: SessionDep, model_id: UUID) -> PossiblePrints:
    """ "Is this the same model?": ended prints without a model that match at least two facts."""
    return prints_that_may_be(session, model_id)
