"""Search by meaning, below the results of the word search."""

from typing import Annotated

from fastapi import APIRouter, Query

from filamentry.ai.schemas_meaning import MeaningResults
from filamentry.alerts.contracts import not_built_yet
from filamentry.core.database import SessionDep

router = APIRouter()


@router.get("/meaning")
def search_by_meaning(
    q: Annotated[str, Query(min_length=1, max_length=200)], session: SessionDep
) -> MeaningResults:
    """At most 6 models, without those that the word search finds."""
    not_built_yet()
