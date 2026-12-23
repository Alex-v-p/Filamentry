"""Response shapes of the history routes."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from filamentry.activity.contracts import ActivityOutcome, ActorType


class ActivityEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    occurred_at: datetime
    actor_type: ActorType
    actor_name: str
    action: str
    target_type: str
    target_id: UUID | None
    target_label: str | None
    outcome: ActivityOutcome
    summary: str
    changes: dict[str, Any]
    source: str | None
    ai: dict[str, Any] | None
    correlation_id: str | None
    corrects_event_id: UUID | None


class ActivityEventDetail(BaseModel):
    event: ActivityEventOut
    # The other events of the same task, oldest first.
    related: list[ActivityEventOut]
    # Larger than the length of ``related`` when the list was cut off; the rest is found by
    # filtering the list on the correlation ID.
    related_total: int
