"""Response shapes of the history routes."""

from datetime import date, datetime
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
    # It doesn't exist any more. Its name has no link then, anywhere in the entry.
    is_gone: bool
    # Only in an entry about several things, such as accepted estimates.
    corrected_by_event_id: UUID | None


class CorrectedCountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    corrected: int
    total: int


class UndoStateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    availability: UndoAvailability
    # Only when undoing is impossible. ``not_offered``: show nothing about undo.
    reason: str | None
    # The entry that undid this one, or the one that stands in the way.
    by_event_id: UUID | None
    by_occurred_at: datetime | None
    # When the newer amount was measured, if the entry in the way is about one.
    by_measured_at: datetime | None
    # What the entry in the way did to the same fields: {"name": {"from": ..., "to": ...}}.
    newer_changes: dict[str, Any]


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
    # "1 of 2 corrected later". Null when it isn't about several things, or none was corrected.
    corrected_count: CorrectedCountOut | None
    # The owner can still answer it, also when ``result`` is ``failed``.
    is_waiting: bool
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
    # At least one step came with the demo data or from the recording.
    sample: bool


class ActivityDayOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # In the time zone of the app.
    day: date
    groups: list[ActivityGroupOut]


class ActivityTotalsOut(BaseModel):
    """For the current filters; a group counts as one."""

    model_config = ConfigDict(from_attributes=True)

    total: int
    sample_total: int
    oldest_at: datetime | None
    # Pass it to ``/activity/new`` as ``recorded_after``. Null: nothing was ever written.
    newest_recorded_at: datetime | None


class ActivityDaysOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # Newest first. The first day can be one that the part before it already began.
    days: list[ActivityDayOut]
    # Pass it as ``before`` for the next part. Null: that's everything.
    older: str | None
    totals: ActivityTotalsOut


class NewActivityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # Each belongs at its own time in the list. At most 100 of ``count``. A group that is in the
    # list already got another step, and moves.
    groups: list[ActivityGroupOut]
    count: int
    totals: ActivityTotalsOut


class ActorCount(BaseModel):
    actor_type: ActorType
    count: int


class ActivityChoices(BaseModel):
    # Every choice of "Who", also with 0.
    actor_types: list[ActorCount]


class KnownItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: str
    id: UUID
    # As the history called it last.
    name: str
    code: str | None
    is_gone: bool
    # Null: not known.
    is_demo: bool | None


class UndoPreview(BaseModel):
    """What an undo would do, from the present value to the one that comes back."""

    changes: dict[str, Any]
    # What else the module tells, such as the amount of each spool before and after.
    facts: dict[str, Any]


class UndoneEntry(UndoPreview):
    # The new entry. Undoing that one puts everything back.
    event_id: UUID


class ActivityEventDetail(BaseModel):
    event: ActivityEventOut
    # The other events of the same task, oldest first.
    related: list[ActivityEventOut]
    # Larger than the length of ``related`` when the list was cut off; the rest is found by
    # filtering the list on the correlation ID.
    related_total: int
