"""Shapes of search by meaning."""

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.ai.contracts import MeaningField


class MeaningQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=200)


class MeaningState(StrEnum):
    READY = "ready"
    BUILDING = "building"  # not every model is compared yet
    OFF = "off"
    NOT_SET_UP = "not_set_up"
    NO_ANSWER = "no_answer"  # not within 5 seconds, waiting included


class MeaningReason(BaseModel):
    """The best pair of words. Without one a model isn't in the answer."""

    word: str  # of the question
    field: MeaningField
    text: str


class CloseModel(BaseModel):
    model_id: UUID
    name: str
    reason: MeaningReason
    sample: bool


class MeaningResults(BaseModel):
    state: MeaningState
    # At most 6, the closest first.
    items: list[CloseModel]
    is_first_clearly_closest: bool
    models_ready: int
    models_total: int
