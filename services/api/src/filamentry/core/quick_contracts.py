"""Shared wire shapes. Each domain still validates its own facts and performs its own writes."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.core.errors import Issue
from filamentry.core.idempotency import fingerprint
from filamentry.core.quantities import Grams, Seconds, UtcInstant
from filamentry.core.signals import Provenance


class QuickWrite(BaseModel):
    basis: str | None = None
    version: int | None = None
    override_tokens: list[str] = Field(default_factory=list)


class UndoRef(BaseModel):
    kind: Literal["printer", "planner", "filament", "activity", "batch"]
    id: UUID


class QuickResult(BaseModel):
    event_id: UUID | None = None
    undo: UndoRef | None = None
    issues: list[Issue] = []


def warning_issue(
    issue: Issue, *, request: QuickWrite, scope: str, current_basis: str
) -> Issue | None:
    """Recompute inside run_once under the domain lock. Consent never bypasses integrity checks."""
    if issue.kind != "warning":
        raise ValueError("Only warnings can be overridden.")

    token = fingerprint(
        {
            "scope": scope,
            "basis": current_basis,
            "warning": issue.model_dump(mode="json", exclude={"token"}),
            "request": request.model_dump(
                mode="json", exclude={"override_tokens"}, exclude_unset=True
            ),
        }
    )
    if token in request.override_tokens:
        return None

    return issue.model_copy(update={"action": "Do it anyway", "token": token})


class UsageLine(BaseModel):
    line_id: UUID | None = None
    spool_id: UUID | None = None
    channel: Annotated[int, Field(ge=1, le=64)] | None = None
    grams: Grams | None = None
    provenance: Provenance = Field(default_factory=lambda: Provenance.MANUAL)
    weigh_in_id: UUID | None = None
    after_weigh_in_g: Grams | None = None
    part_after_unknown: bool = Field(default_factory=bool)


class ContentResult(BaseModel):
    revision_id: UUID
    good: Annotated[int, Field(ge=0, le=1000)] | None = None
    failed: Annotated[int, Field(ge=0, le=1000)] | None = None
    fit: Literal["untested", "fit_confirmed", "poor_fit", "failed"] | None = None


class ResultPatch(QuickWrite):
    patch: bool = Field(default_factory=bool)
    corrects: int | None = None
    lines: Annotated[list[UsageLine], Field(max_length=64)] | None = None
    contents: list[ContentResult] | None = None


class RecordRun(ResultPatch):
    action: Literal["started", "good", "failed", "unknown"]
    attempt_id: UUID | None = None


class QueueCreate(QuickWrite):
    model_id: UUID
    part_id: UUID | None = None
    revision_id: UUID | None = None
    plate_id: UUID | None = None
    plate_ids: list[UUID] | None = None
    sets: Annotated[int, Field(ge=1)] = 1
    priority: Literal["next", "normal"] = "normal"
    mode: Literal["reuse", "another_set"] = "reuse"


class QueuePatch(QuickWrite):
    version: int
    operation: Literal[
        "next", "increment", "decrement", "skip", "resume", "remove", "reuse_pieces", "remove_retry"
    ]
    failed_print_id: UUID | None = None
    piece_ids: list[UUID] | None = None


class QueueItem(QuickResult):
    item_id: UUID
    project_id: UUID | None
    run_ids: list[UUID]
    missing_part_ids: list[UUID]
    state: str
    reasons: list[str]
    version: int


class ForecastRow(BaseModel):
    item_id: UUID
    run_id: UUID | None
    state: str
    reasons: list[str]
    duration_s: Seconds | None
    starts_at: UtcInstant | None
    estimate_g: Grams | None
    reserved_g: Grams | None


class QueueForecast(BaseModel):
    basis: str
    next_run_id: UUID | None
    rows: list[ForecastRow]
    ready: int
    waiting: int


class UploadReceipt(BaseModel):
    stored: bool
    file_id: UUID | None
    entry_id: UUID | None
    status: str
    reason: str | None


class DropFinish(BaseModel):
    item_ids: list[UUID]


class DropUndo(BaseModel):
    basis: str


class DropSummary(BaseModel):
    saved: int
    refused: int
    pending: int
    review: int


class StockReview(BaseModel):
    review_id: UUID
    attempt_id: UUID
    settlement_number: int
    from_spool_id: UUID | None
    to_spool_id: UUID | None
    grams: Grams | None


class ReviewAnswer(QuickWrite):
    attempt_id: UUID
    settlement_number: int
    decision: Literal["move", "keep", "later", "split"]
    to_spool_id: UUID | None = None
    grams: Grams | None = None


class ApplyWeighIn(QuickWrite):
    attempt_id: UUID
    version: int
    basis: str


class AppliedWeighIn(QuickResult):
    used_g: Grams
    event_id: UUID


class HomeAlerts(BaseModel):
    actionable_count: int
    as_of: UtcInstant
