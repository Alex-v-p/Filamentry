"""Search by meaning, below the results of the word search."""

from fastapi import APIRouter

from filamentry.ai import meaning
from filamentry.ai.schemas_meaning import MeaningQuestion, MeaningResults

router = APIRouter()


# A POST that only reads: the server logs every address it is called with, and the words that were
# typed are kept nowhere.
@router.post("/meaning")
def search_by_meaning(body: MeaningQuestion) -> MeaningResults:
    """At most 6 models, without those that the word search finds."""
    return meaning.find(body.question)
