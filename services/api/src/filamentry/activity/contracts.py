"""What other modules use to record history.

An entry is never rewritten, so everything its sentence will ever need is stored with it. What can
change later (undone, corrected, whether undo is still possible) is worked out from newer entries.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from string.templatelib import Template
from typing import Any, Literal, Never
from uuid import UUID

from pydantic import ConfigDict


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
    """What an entry is about, worked out from its action and target (``activity/topics.py``)."""

    MODELS = "models"
    FILAMENT = "filament"
    PLANS = "plans"
    PRINTS = "prints"
    ALERTS = "alerts"
    # Also sign-in, storage and everything that belongs to no other topic.
    SETTINGS = "settings"


# --- What a sentence is made of -----------------------------------------------------------------
#
# ``type`` tells the parts apart in the database and in the API. Every part holds plain data: a name
# with < or { in it is a name, never markup.


class _OnlyInTemplates:
    """Refuses to become text, so that f"…" written for t"…" fails instead of being stored."""

    def __str__(self) -> Never:
        raise self._not_text()

    def __format__(self, format_spec: str) -> Never:
        raise self._not_text()

    def _not_text(self) -> TypeError:
        return TypeError(f'A {type(self).__name__} is not text. Write the sentence as t"…".')


class _Part(_OnlyInTemplates):
    # The API always sends the fields with a default too, so its schema lists them as required.
    __pydantic_config__ = ConfigDict(json_schema_serialization_defaults_required=True)


@dataclass(frozen=True)
class TextPart(_Part):
    text: str
    type: Literal["text"] = "text"

    @property
    def plain(self) -> str:
        return self.text


@dataclass(frozen=True)
class LinkPart(_Part):
    """A link to an item, with the name (and for a spool the code) of that moment."""

    kind: str
    id: UUID
    name: str
    code: str | None = None
    type: Literal["link"] = "link"

    @property
    def plain(self) -> str:
        return f"{self.name} {self.code}" if self.code else self.name


@dataclass(frozen=True)
class NamePart(_Part):
    """A bold name without a link, such as the name a model had before."""

    text: str
    type: Literal["name"] = "name"

    @property
    def plain(self) -> str:
        return self.text


@dataclass(frozen=True)
class SuggestedTagPart(_Part):
    text: str
    type: Literal["suggested_tag"] = "suggested_tag"

    @property
    def plain(self) -> str:
        return self.text


@dataclass(frozen=True)
class AcceptedTagPart(_Part):
    text: str
    type: Literal["accepted_tag"] = "accepted_tag"

    @property
    def plain(self) -> str:
        return self.text


SentencePart = TextPart | LinkPart | NamePart | SuggestedTagPart | AcceptedTagPart


@dataclass(frozen=True)
class Sentence(_OnlyInTemplates):
    """A finished sentence. Inside another one it is taken over as it is."""

    parts: tuple[SentencePart, ...]


# How a module writes a sentence: close to its row in docs/design/D9.md, "What is written down".
#
#     t"Moved {grams} of {print} from {old_spool} to {new_spool}"
#
# Between the braces goes a ``LinkedItem`` (becomes a link and is added to the items of the entry),
# one of the parts above, text, a whole number, another wording, or a list of these ("A, B and C").
# None is refused: say in words what is unknown. ``activity/sentences.py`` has helpers.
Wording = str | Template | Sentence


@dataclass(frozen=True)
class LinkedItem(_OnlyInTemplates):
    """One thing an entry belongs to, as it was called at that moment.

    ``code`` is the code on a spool, and required for one. ``sentence`` and ``detail`` are what the
    history of this item shows when that differs from the entry's own: "You reserved 565 g", "For
    six plates of NAS enclosure". ``facts`` are for filters and tests, never for making text.

    The same item may stand in an entry more than once, for example as a bare link too. Its texts
    and facts are then put together; different ones are refused.
    """

    kind: str
    id: UUID
    name: str | None
    code: str | None = None
    facts: dict[str, Any] = field(default_factory=dict)
    sentence: Wording | None = None
    detail: Wording | None = None


@dataclass(frozen=True)
class UndoRule:
    """Whether the owner can undo an entry, decided when it is recorded.

    ``depends_on`` names the values that must still be as this entry left them, for example
    ``spool.anchor:<id>``. A later entry that lists such a name in ``ends_undo`` makes undoing
    impossible, until that later entry is undone itself. Undoing and putting back change the
    values too, without naming them again.
    """

    possible: bool
    # A stable code, when it is not possible: ``pictures_deleted``.
    reason: str | None = None
    depends_on: tuple[str, ...] = ()


NOT_OFFERED = "not_offered"
CHANGED_SINCE = "changed_since"
# It came with the demo data, and what it is about is the owner's own: a setting.
SAMPLE_ENTRY = "sample_entry"
# What it is about went away with the demo data.
DEMO_REMOVED = "demo_removed"

# The default: the entry has no undo at all, so nothing about undo is shown.
NO_UNDO = UndoRule(possible=False, reason=NOT_OFFERED)


@dataclass(frozen=True)
class ActivityEvent:
    """One meaningful action, with the finished ``sentence`` and the line under it (``detail``).

    Both are stored as they are and never made again. ``facts`` and ``changes`` are for filters,
    undo and tests. ``changes`` holds ``{"field": {"from": ..., "to": ..., "unit": ...}}``; an
    unknown value is null, the unit is left out where there is none (``sentences.change``). Both
    hold JSON values only: grams as strings, instants as ISO text. No secrets, raw prompts, file
    contents or polling results. ``dedupe_key`` makes a redelivered event a no-op.

    ``summary`` is for callers that have no ``sentence`` yet: their text is stored as one plain
    part. An event has one of the two.
    """

    actor: Actor
    action: str  # "<thing>.<past tense>", for example "spool.weighed"
    target_type: str
    target_id: UUID | None
    summary: str | None = None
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
    # Everything the entry belongs to. The target and the links in the text are added when they are
    # missing, and for an undo the items of the entry it undoes.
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
    sentence: Wording | None = None
    detail: Wording | None = None

    def __post_init__(self) -> None:
        if (self.summary is None) == (self.sentence is None):
            raise ValueError("An event has a sentence, or a summary while it has none yet.")


class UndoAvailability(StrEnum):
    POSSIBLE = "possible"
    UNDONE = "undone"
    IMPOSSIBLE = "impossible"


@dataclass(frozen=True)
class UndoState:
    """Worked out from newer entries at the moment of reading, never stored.

    ``by_event_id`` is the entry that undid this one, or the one that stands in the way: a newer
    value, or the undo that took away the value this entry left.
    ``reason`` is a code and only set when undoing is impossible.
    ``by_measured_at`` is set when that entry is about an amount (its fact ``measured_at``), because
    a weighing can be entered later than it was made.
    ``newer_changes`` are the changes of the entry in the way to the same fields, in the form of
    ``ActivityEvent.changes``: what "to" says is the present value.
    """

    availability: UndoAvailability
    reason: str | None = None
    by_event_id: UUID | None = None
    by_occurred_at: datetime | None = None
    by_measured_at: datetime | None = None
    newer_changes: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class EntryItem:
    """A linked item as it was stored. No sentence of its own: the entry's sentence counts.

    Worked out on reading: ``is_gone``, when it doesn't exist any more, and
    ``corrected_by_event_id``, in an entry about several things that were each corrected later.
    """

    kind: str
    id: UUID
    name: str | None
    code: str | None
    facts: dict[str, Any]
    sentence: tuple[SentencePart, ...]
    detail: tuple[SentencePart, ...]
    is_gone: bool = False
    corrected_by_event_id: UUID | None = None


@dataclass(frozen=True)
class CorrectedCount:
    """Of an entry about several prints: "1 of 2 corrected later"."""

    corrected: int
    total: int


@dataclass(frozen=True)
class ActivityEntry:
    """A stored event, as it is read back.

    ``summary`` is the sentence and the line under it as plain text, for search. ``result`` is
    also ``corrected`` when only some of several things were; ``corrected_count`` tells.
    ``is_waiting``: the owner can still answer it, also when the result says something else, such
    as a failed print that isn't confirmed yet.
    """

    id: UUID
    occurred_at: datetime
    actor_type: ActorType
    actor_name: str
    action: str
    target_type: str
    target_id: UUID | None
    target_label: str | None
    outcome: ActivityOutcome
    sentence: tuple[SentencePart, ...]
    detail: tuple[SentencePart, ...]
    summary: str
    changes: dict[str, Any]
    source: str | None
    ai: dict[str, Any] | None
    correlation_id: str | None
    corrects_event_id: UUID | None
    recorded_at: datetime
    topic: ActivityTopic
    facts: dict[str, Any]
    items: tuple[EntryItem, ...]
    sample: bool
    undoes_event_id: UUID | None
    result: ActivityResult
    corrected_by_event_id: UUID | None
    undo: UndoState
    corrected_count: CorrectedCount | None = None
    is_waiting: bool = False


@dataclass(frozen=True)
class UndoText:
    """The words of an undo, or of putting something back."""

    sentence: Wording
    detail: Wording


@dataclass(frozen=True)
class ActivityGroup:
    """Everything that followed from one request, oldest step first.

    ``occurred_at`` is the time of its last step. ``step_count`` is larger than the number of
    ``steps`` when the list was cut off. ``sample`` when one step is, shown or not.
    """

    correlation_id: str | None
    occurred_at: datetime
    steps: tuple[ActivityEntry, ...]
    step_count: int
    sample: bool


@dataclass(frozen=True)
class ActivityFilter:
    """Different fields narrow the result; the choices inside one field widen it.

    An empty field leaves it open. ``since`` is included, ``until`` is not. ``text`` is searched in
    the sentence, the line under it and the names and codes of the linked items.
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
