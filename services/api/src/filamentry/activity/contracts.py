"""What other modules use to record history."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID


class ActorType(StrEnum):
    OWNER = "owner"
    APP = "app"
    CONNECTOR = "connector"
    AI = "ai"


@dataclass(frozen=True)
class Actor:
    type: ActorType
    name: str


OWNER = Actor(ActorType.OWNER, "owner")
APP = Actor(ActorType.APP, "filamentry")


class ActivityOutcome(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    PROPOSED = "proposed"
    REJECTED = "rejected"


@dataclass(frozen=True)
class ActivityEvent:
    """One meaningful action. ``summary`` is a sentence the owner can read.

    ``changes`` holds ``{"field": {"from": ..., "to": ...}}``. No secrets, raw prompts, file
    contents or polling results. ``dedupe_key`` makes a redelivered event a no-op.
    """

    actor: Actor
    action: str  # "<thing>.<past tense>", for example "spool.weighed"
    target_type: str
    target_id: UUID | None
    summary: str
    outcome: ActivityOutcome = ActivityOutcome.SUCCEEDED
    target_label: str | None = None
    changes: dict[str, Any] = field(default_factory=dict)
    source: str | None = None
    # AI only: capability, model or fixture version, evidence references, approval, disposition.
    ai: dict[str, Any] | None = None
    corrects_event_id: UUID | None = None
    dedupe_key: str | None = None


@dataclass(frozen=True)
class ActivityEntry:
    """A stored event, as it is read back."""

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


@dataclass(frozen=True)
class ActivityFilter:
    """Every field narrows the result; None leaves it open.

    ``since`` is included, ``until`` is not. ``text`` is searched in the summary and target label.
    """

    since: datetime | None = None
    until: datetime | None = None
    actor_type: ActorType | None = None
    action: str | None = None
    target_type: str | None = None
    target_id: UUID | None = None
    outcome: ActivityOutcome | None = None
    correlation_id: UUID | None = None
    text: str | None = None
