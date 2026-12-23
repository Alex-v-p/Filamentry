"""What other modules use to record history.

An entry is never rewritten, so everything its sentence will ever need is stored with it. What can
change later (undone, corrected, whether undo is still possible) is worked out from newer entries.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID


class ActorType(StrEnum):
    OWNER = "owner"
    # Filamentry itself: background work, schedules.
    APP = "app"
    # The printer, as its observer reported it.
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
    # Something the printer did or the app noticed; nobody saved anything.
    SEEN = "seen"


class ActivityResult(StrEnum):
    """How an entry reads now: its outcome, unless a newer entry undid or corrected it."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    PROPOSED = "proposed"
    REJECTED = "rejected"
    SEEN = "seen"
    CORRECTED = "corrected"
    UNDONE = "undone"


class ActivityTopic(StrEnum):
    """What an entry is about, worked out from its ``target_type``."""

    MODELS = "models"
    FILAMENT = "filament"
    PLANS = "plans"
    PRINTS = "prints"
    ALERTS = "alerts"
    # Also sign-in, storage and every kind that is not listed below.
    SETTINGS = "settings"


TOPIC_KINDS: Mapping[ActivityTopic, frozenset[str]] = {
    ActivityTopic.MODELS: frozenset(
        {
            "library",
            "model",
            "part",
            "revision",
            "source",
            "tag",
            "collection",
            "file",
            "import",
            "plate",
            "estimate",
            "ai_proposal",
        }
    ),
    ActivityTopic.FILAMENT: frozenset({"spool", "slot", "reservation"}),
    ActivityTopic.PLANS: frozenset({"plan", "print_project", "planned_run", "schedule"}),
    ActivityTopic.PRINTS: frozenset({"attempt", "print"}),
    ActivityTopic.ALERTS: frozenset({"alert", "incident"}),
}


@dataclass(frozen=True)
class LinkedItem:
    """One thing an entry belongs to, as it was called at that moment.

    ``code`` is the code on a spool. ``facts`` are for the sentence in the history of this item
    when it differs from the entry's own, such as the grams reserved on this one spool.
    """

    kind: str
    id: UUID
    name: str | None
    code: str | None = None
    facts: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class UndoRule:
    """Whether the owner can undo an entry, decided when it is recorded.

    ``depends_on`` names the values that must still be as this entry left them, for example
    ``spool.anchor:<id>``. A later entry that lists such a name in ``ends_undo`` makes undoing
    impossible, until that later entry is undone itself.
    """

    possible: bool
    # A stable code, when it is not possible: ``pictures_deleted``.
    reason: str | None = None
    depends_on: tuple[str, ...] = ()


NOT_OFFERED = "not_offered"
CHANGED_SINCE = "changed_since"

# The default: the entry has no undo at all, so nothing about undo is shown.
NO_UNDO = UndoRule(possible=False, reason=NOT_OFFERED)


@dataclass(frozen=True)
class ActivityEvent:
    """One meaningful action. ``summary`` is a sentence the owner can read.

    ``facts`` holds what that sentence is made of (amounts, percentages, causes), so it can be
    written differently later. ``changes`` holds ``{"field": {"from": ..., "to": ...}}``; an
    unknown value is null. Both hold JSON values only: grams as strings, instants as ISO text. No
    secrets, raw prompts, file contents or polling results. ``dedupe_key`` makes a redelivered
    event a no-op.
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
    # The entry whose value this one replaces with a better one. For an undo: ``undoes_event_id``.
    corrects_event_id: UUID | None = None
    dedupe_key: str | None = None
    facts: dict[str, Any] = field(default_factory=dict)
    # Everything the entry belongs to. The target is added when it is missing.
    items: tuple[LinkedItem, ...] = ()
    # When it happened, if that is not now: an outage that began before it was noticed.
    occurred_at: datetime | None = None
    # Came with the demo data or from the recording. What the owner does is never a sample.
    sample: bool = False
    undo: UndoRule = NO_UNDO
    # Names from other entries' ``depends_on`` that this entry changes, with a reason code.
    ends_undo: dict[str, str] = field(default_factory=dict)
    # Makes this entry the undo of another one, which must still be possible to undo. It can be
    # undone itself under the rule of that entry.
    undoes_event_id: UUID | None = None


class UndoAvailability(StrEnum):
    POSSIBLE = "possible"
    UNDONE = "undone"
    IMPOSSIBLE = "impossible"


@dataclass(frozen=True)
class UndoState:
    """Worked out from newer entries at the moment of reading, never stored.

    ``by_event_id`` is the entry that undid this one, or the newest one that stands in the way.
    ``reason`` is a code and only set when undoing is impossible.
    """

    availability: UndoAvailability
    reason: str | None = None
    by_event_id: UUID | None = None
    by_occurred_at: datetime | None = None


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
    recorded_at: datetime
    topic: ActivityTopic
    facts: dict[str, Any]
    items: tuple[LinkedItem, ...]
    sample: bool
    undoes_event_id: UUID | None
    result: ActivityResult
    corrected_by_event_id: UUID | None
    undo: UndoState


@dataclass(frozen=True)
class ActivityGroup:
    """Everything that followed from one request, oldest step first.

    ``occurred_at`` is the time of its last step. ``step_count`` is larger than the number of
    ``steps`` when the list was cut off.
    """

    correlation_id: str | None
    occurred_at: datetime
    steps: tuple[ActivityEntry, ...]
    step_count: int


@dataclass(frozen=True)
class ActivityFilter:
    """Different fields narrow the result; the choices inside one field widen it.

    An empty field leaves it open. ``since`` is included, ``until`` is not. ``text`` is searched in
    the summary and in the names and codes of the linked items.
    """

    since: datetime | None = None
    until: datetime | None = None
    actor_types: tuple[ActorType, ...] = ()
    actions: tuple[str, ...] = ()
    topics: tuple[ActivityTopic, ...] = ()
    target_types: tuple[str, ...] = ()
    # Any linked item, not only the target.
    item_ids: tuple[UUID, ...] = ()
    results: tuple[ActivityResult, ...] = ()
    correlation_ids: tuple[UUID, ...] = ()
    text: str | None = None
