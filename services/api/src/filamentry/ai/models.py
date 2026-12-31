"""Tables owned by the ai module. No other module reads or writes them.

Here are the switches, the node and the runs. The other tables stand with their part of the module;
importing them here fills the shared metadata.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.ai.ask_models import ChangePanel, LibraryChange
from filamentry.ai.detection_models import (
    DetectionChange,
    DetectionReport,
    DetectionSample,
    DetectionSettings,
    DetectionSwitch,
    DetectionWatch,
    SavedPicture,
    SavedPrint,
)
from filamentry.ai.meaning_models import MeaningText
from filamentry.ai.tag_models import Proposal, Suggestion
from filamentry.ai.trial_models import Trial, TrialFrame, TrialPicture, TrialRun, TrialScore
from filamentry.core.database import (
    Base,
    CreatedMixin,
    IdMixin,
    TimestampMixin,
    VersionMixin,
)

__all__ = [
    "ChangePanel",
    "Controls",
    "DetectionChange",
    "DetectionReport",
    "DetectionSample",
    "DetectionSettings",
    "DetectionSwitch",
    "DetectionWatch",
    "Health",
    "LibraryChange",
    "MeaningText",
    "Proposal",
    "Run",
    "RunItem",
    "SavedPicture",
    "SavedPrint",
    "Suggestion",
    "Trial",
    "TrialFrame",
    "TrialPicture",
    "TrialRun",
    "TrialScore",
    "WaitingTurn",
]


# ── Controls and health (one row each) ──────────────────────────────────────────────────────────
class Controls(VersionMixin, TimestampMixin, Base):
    __tablename__ = "ai_controls"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    enabled: Mapped[bool]
    ask_enabled: Mapped[bool]
    tags_enabled: Mapped[bool]
    summaries_enabled: Mapped[bool]
    detection_enabled: Mapped[bool]
    auto_generate: Mapped[bool]
    auto_accept_tags: Mapped[bool]
    queue_limit: Mapped[int]
    run_timeout_s: Mapped[int]
    background_expiry_s: Mapped[int]
    detection_sensitivity: Mapped[str]
    detection_persistence_s: Mapped[int]
    meaning_on: Mapped[bool] = mapped_column(default=True)
    sample_ai_on: Mapped[bool] = mapped_column(default=False)


class Health(Base):
    __tablename__ = "ai_health"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    state: Mapped[str]
    detail: Mapped[str | None]
    # What a connection test found the model can do; None until tested.
    capabilities: Mapped[dict[str, Any] | None]
    checked_at: Mapped[datetime]
    # Since when it is in this state, for "Doesn't answer since 18:24".
    state_since: Mapped[datetime | None]
    # The last connection test, a result per step; and which steps failed and didn't pass since,
    # which decides which features can work.
    test_steps: Mapped[dict[str, Any] | None]
    tested_at: Mapped[datetime | None]


# ── Runs ──────────────────────────────────────────────────────────────────────────
class Run(IdMixin, CreatedMixin, Base):
    __tablename__ = "ai_runs"
    __table_args__ = (Index("ix_ai_runs_status", "status", "created_at"),)

    feature: Mapped[str]
    status: Mapped[str]
    provider_kind: Mapped[str]
    model_name: Mapped[str | None]
    sample: Mapped[bool]
    model_id: Mapped[UUID | None] = mapped_column(index=True)
    # What is needed to run it again: the model, or the owner's question. Never a built prompt.
    request: Mapped[dict[str, Any]]
    # References only: record ids and field names.
    inputs: Mapped[dict[str, Any]]
    result: Mapped[dict[str, Any] | None]
    error_code: Mapped[str | None]
    error: Mapped[str | None]
    job_id: Mapped[UUID | None]
    correlation_id: Mapped[str]
    retry_of: Mapped[UUID | None]
    expires_at: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    started_by: Mapped[str | None]  # contracts.RunStarter; None: not noted
    # Until then the question and its answer are kept; None: it holds neither.
    kept_until: Mapped[datetime | None]


class RunItem(IdMixin, Base):
    """One model of a run over several. A run about one thing has none."""

    __tablename__ = "ai_run_items"
    __table_args__ = (UniqueConstraint("run_id", "position"),)

    run_id: Mapped[UUID] = mapped_column(ForeignKey("ai_runs.id", ondelete="CASCADE"))
    model_id: Mapped[UUID] = mapped_column(index=True)
    position: Mapped[int]
    state: Mapped[str]  # contracts.RunItemState
    reason: Mapped[str | None]  # why it isn't done
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class WaitingTurn(IdMixin, CreatedMixin, Base):
    """Who waits for the one model call at a time (``turns.py``)."""

    __tablename__ = "ai_waiting_turns"
    __table_args__ = (Index("ix_ai_waiting_turns_queue", "queue", "created_at"),)

    queue: Mapped[str]  # turns.Queue
    run_id: Mapped[UUID | None]
    # After this it no longer counts, so a waiter that died blocks nobody.
    ends_at: Mapped[datetime]
