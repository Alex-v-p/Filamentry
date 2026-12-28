"""Search by meaning, below the results of the word search."""

from typing import Annotated

from fastapi import APIRouter, Query

from filamentry.ai import meaning
from filamentry.ai.schemas_meaning import MeaningResults

router = APIRouter()


@router.get("/meaning")
def search_by_meaning(q: Annotated[str, Query(min_length=1, max_length=200)]) -> MeaningResults:
    """At most 6 models, without those that the word search finds."""
    return meaning.find(q)
