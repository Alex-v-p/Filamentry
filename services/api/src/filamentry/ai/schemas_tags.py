"""Shapes of suggested tags, automatic tags and suggested descriptions."""

from enum import StrEnum
from typing import Annotated, Any, Self
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from filamentry.ai.answers import LibraryFilter, PlateFilter
from filamentry.ai.contracts import (
    Feature,
    ProposalKind,
    ProposalStatus,
    ProviderKind,
    SuggestionMaker,
    SuggestionState,
)
from filamentry.ai.schemas import FromRecord, RunRow
from filamentry.ai.schemas_ask import AnswerPart
from filamentry.ai.text import PlainText, VisibleText
from filamentry.core.pagination import Page
from filamentry.core.quantities import Seconds, UtcInstant

TagText = Annotated[VisibleText, Field(min_length=1, max_length=40)]


# ── The page "Suggested tags" ───────────────────────────────────────────────────────────────────
class SuggestionView(StrEnum):
    REVIEW = "review"
    AI = "ai"
    RULES = "rules"
    REJECTED = "rejected"
    ADDED = "added"  # by AI, by itself


class ChangedSince(StrEnum):
    """What changed since the suggestion was made. It then can't be accepted."""

    NAME = "name"
    NOTES = "notes"
    OTHER_NAMES = "other_names"
    REVISION = "revision"
    TAGS = "tags"
    FILAMENT_OR_PLAN = "filament_or_plan"
    PRINTS = "prints"  # a print or a fit result; only of a description


class TagSuggestionOut(BaseModel):
    id: UUID
    tag: str
    maker: SuggestionMaker
    state: SuggestionState
    reason: list[AnswerPart]
    sample: bool
    changed_since: ChangedSince | None
    # The owner's own word, or the tag that the model had already.
    changed_to: str | None
    existing_tag: str | None
    is_automatic: bool
    made_at: UtcInstant
    decided_at: UtcInstant | None


class ModelSuggestions(BaseModel):
    model_id: UUID
    model_name: str
    is_demo: bool
    own_tags: list[str]
    own_tags_only: bool
    suggestions: list[TagSuggestionOut]


class SuggestionCounts(BaseModel):
    review: int
    ai: int
    rules: int
    rejected: int
    added: int


class SuggestedTags(Page[ModelSuggestions]):
    counts: SuggestionCounts
    never_looked_at: int
    # A tag run that goes on, waits or stopped halfway.
    run: RunRow | None


class SuggestionDecision(StrEnum):
    ACCEPT = "accept"
    REJECT = "reject"
    CHANGE = "change"
    DROP = "drop"
    UNDO = "undo"


class TagDecisionRequest(BaseModel):
    suggestion_id: UUID
    decision: SuggestionDecision
    # Only with ``change``.
    tag: TagText | None = None

    @model_validator(mode="after")
    def a_word_only_with_change(self) -> Self:
        if (self.decision is SuggestionDecision.CHANGE) != (self.tag is not None):
            raise ValueError("Send a tag with a change, and only then.")

        return self


class TagDecisionsRequest(BaseModel):
    decisions: Annotated[list[TagDecisionRequest], Field(min_length=1, max_length=200)]


class TagDecisionResult(BaseModel):
    """Each is saved by itself. ``error_code`` None: it was saved."""

    suggestion_id: UUID
    # As it is now, also after a refusal. None: there is no such suggestion. A decision on one that
    # a newer run replaced counts for the new one, which then stands here with its own ID.
    suggestion: TagSuggestionOut | None
    error_code: str | None
    # Accepted, but the model had the tag already: what to show, without an undo.
    message: str | None


class TagDecisionResults(BaseModel):
    results: list[TagDecisionResult]


class AllowAgainRequest(BaseModel):
    suggestion_ids: Annotated[list[UUID], Field(min_length=1, max_length=200)]


class AllowedAgain(BaseModel):
    allowed: int


# ── Asking for more ─────────────────────────────────────────────────────────────────────────────
class TagRunRequest(BaseModel):
    """``model_ids`` None: the models never looked at, the newest first."""

    model_ids: Annotated[list[UUID], Field(min_length=1, max_length=100)] | None
    with_rules: bool
    with_ai: bool

    @model_validator(mode="after")
    def a_maker(self) -> Self:
        if not (self.with_rules or self.with_ai):
            raise ValueError("Choose rules, AI or both.")

        return self


class TagRunStarted(BaseModel):
    from_rules: int
    # None: rules only.
    run: RunRow | None


class TagRunPreview(BaseModel):
    models: int
    expected_s: Seconds | None  # None: no history


# ── Tags that AI added by itself ────────────────────────────────────────────────────────────────
class AutomaticTagsRequest(BaseModel):
    suggestion_ids: Annotated[list[UUID], Field(min_length=1, max_length=200)]


class AutomaticTagsChanged(BaseModel):
    changed: int
    # The entry in Activity. None: nothing changed, or there is one per tag.
    event_id: UUID | None
    # All entries, for example to undo "Keep as mine" for several tags.
    event_ids: list[UUID]


# ── On a model page ─────────────────────────────────────────────────────────────────────────────
class SuggestedDescription(BaseModel):
    id: UUID
    status: ProposalStatus
    parts: list[AnswerPart]
    sample: bool
    model_version: str | None
    made_at: UtcInstant
    changed_since: ChangedSince | None


class SuggestionsOfModel(BaseModel):
    tags: list[TagSuggestionOut]
    description: SuggestedDescription | None
    description_run: RunRow | None


class DescriptionChoice(StrEnum):
    ACCEPT = "accept"
    REJECT = "reject"
    DROP = "drop"  # out of date and not wanted; not remembered
    UNDO = "undo"


class DescriptionDecision(BaseModel):
    """A text that the owner edits first is saved with "Edit" of the model, as his own."""

    decision: DescriptionChoice


# ── The older routes, until the ones above take over ────────────────────────────────────────────
class SuggestRequest(BaseModel):
    model_ids: Annotated[list[UUID], Field(min_length=1, max_length=100)]
    features: Annotated[list[Feature], Field(min_length=1, max_length=2)] = [Feature.TAGS]


class ProposalOut(FromRecord):
    id: UUID
    run_id: UUID
    kind: ProposalKind
    model_id: UUID | None
    model_name: str | None
    value: dict[str, Any]
    based_on: dict[str, Any]
    evidence: dict[str, Any]
    provider_kind: ProviderKind
    model_version: str | None
    sample: bool
    status: ProposalStatus
    automatic: bool
    accepted_value: dict[str, Any] | None
    # Accepted while the model had this tag already, as it is written there: nothing was added, so
    # there is nothing to undo. ``message`` is what to show for it.
    existing_tag: str | None
    message: str | None = None
    correlation_id: str
    created_at: UtcInstant
    decided_at: UtcInstant | None


class AcceptRequest(BaseModel):
    # The owner's wording when he edited a tag or a text.
    value: Annotated[PlainText, Field(min_length=1, max_length=2000)] | None = None
    # His filters when he edited a suggested search filter.
    library_filter: LibraryFilter | None = None
    plate_filter: PlateFilter | None = None

    @model_validator(mode="after")
    def one_edit_at_most(self) -> Self:
        if sum(item is not None for item in self.edits()) > 1:
            raise ValueError("Send one edited value, not several.")

        return self

    def edits(self) -> tuple[str | LibraryFilter | PlateFilter | None, ...]:
        return (self.value, self.library_filter, self.plate_filter)

    def edited(self) -> str | LibraryFilter | PlateFilter | None:
        return next((item for item in self.edits() if item is not None), None)


class Decision(AcceptRequest):
    proposal_id: UUID
    accept: bool


class DecisionsRequest(BaseModel):
    decisions: Annotated[list[Decision], Field(min_length=1, max_length=200)]


class DecisionResult(BaseModel):
    proposal_id: UUID
    status: ProposalStatus | None
    error_code: str | None = None
    error: str | None = None
    # Accepted, but the model had the tag already: what to show, without an undo.
    message: str | None = None


class DecisionResults(BaseModel):
    results: list[DecisionResult]


class SummaryOut(BaseModel):
    """The accepted summary. None values: there is none yet."""

    model_id: UUID
    text: str | None
    proposal_id: UUID | None
    edited: bool
    sample: bool
    model_version: str | None
