"""Response shapes of the history routes."""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from filamentry.activity.contracts import (
    ActivityOutcome,
    ActivityResult,
    ActivityTopic,
    ActorType,
    SentencePart,
    UndoAvailability,
)

# Shown in this order, without spaces added. The page never makes or changes a sentence.
SentenceOut = list[Annotated[SentencePart, Field(discriminator="type")]]


class LinkedItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: str
    id: UUID
    # As it was called at that moment.
    name: str | None
    code: str | None
    facts: dict[str, Any]
    # For the history of this item. Empty: the sentence of the entry counts.
    sentence: SentenceOut
    detail: SentenceOut


class UndoStateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    availability: UndoAvailability
    # Only when undoing is impossible. ``not_offered``: show nothing about undo.
    reason: str | None
    # The entry that undid this one, or the one that stands in the way.
    by_event_id: UUID | None
    by_occurred_at: datetime | None


class ActivityEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    occurred_at: datetime
    # When it was written, by the real clock. Never shown; it tells which entries are new.
    recorded_at: datetime
    actor_type: ActorType
    actor_name: str
    action: str
    topic: ActivityTopic
    target_type: str
    target_id: UUID | None
    target_label: str | None
    items: list[LinkedItemOut]
    # ``outcome`` is what was recorded, ``result`` how the entry reads now.
    outcome: ActivityOutcome
    result: ActivityResult
    sentence: SentenceOut
    # The line under the sentence; empty when there is none.
    detail: SentenceOut
    # Both as plain text.
    summary: str
    facts: dict[str, Any]
    changes: dict[str, Any]
    source: str | None
    sample: bool
    ai: dict[str, Any] | None
    correlation_id: str | None
    corrects_event_id: UUID | None
    corrected_by_event_id: UUID | None
    undoes_event_id: UUID | None
    undo: UndoStateOut


class ActivityGroupOut(BaseModel):
    """What followed from one request. A single entry is a group of one step."""

    model_config = ConfigDict(from_attributes=True)

    correlation_id: str | None
    # The time of the last step.
    occurred_at: datetime
    # Oldest first. Shorter than ``step_count`` when the list was cut off.
    steps: list[ActivityEventOut]
    step_count: int


class ActivityEventDetail(BaseModel):
    event: ActivityEventOut
    # The other events of the same task, oldest first.
    related: list[ActivityEventOut]
    # Larger than the length of ``related`` when the list was cut off; the rest is found by
    # filtering the list on the correlation ID.
    related_total: int
