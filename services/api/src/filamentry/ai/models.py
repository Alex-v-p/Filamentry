"""Tables owned by the ai module. No other module reads or writes them."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey, Index, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.database import (
    Base,
    CreatedMixin,
    IdMixin,
    TimestampMixin,
    VersionMixin,
)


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


class Health(Base):
    __tablename__ = "ai_health"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    state: Mapped[str]
    detail: Mapped[str | None]
    # What a connection test found the model can do; None until tested.
    capabilities: Mapped[dict[str, Any] | None]
    checked_at: Mapped[datetime]


# ── Runs and proposals ──────────────────────────────────────────────────────────────────────────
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


class Proposal(IdMixin, VersionMixin, TimestampMixin, Base):
    __tablename__ = "ai_proposals"
    __table_args__ = (
        # A rerun never stacks a second copy of a suggestion that still waits.
        Index(
            "uq_ai_proposals_pending",
            "model_id",
            "kind",
            "normalised",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
    )

    run_id: Mapped[UUID] = mapped_column(ForeignKey("ai_runs.id"), index=True)
    kind: Mapped[str]
    model_id: Mapped[UUID | None] = mapped_column(index=True)
    model_name: Mapped[str | None]
    value: Mapped[dict[str, Any]]
    normalised: Mapped[str] = mapped_column(Text)
    based_on: Mapped[dict[str, Any]]
    evidence: Mapped[dict[str, Any]]
    provider_kind: Mapped[str]
    model_version: Mapped[str | None]
    sample: Mapped[bool]
    status: Mapped[str]
    automatic: Mapped[bool]
    accepted_value: Mapped[dict[str, Any] | None]
    # Accepted while the model had this tag already, as it is written there: nothing was added.
    existing_tag: Mapped[str | None]
    # The id the library knows this tag suggestion by; an edited tag gets a new one.
    library_proposal_id: Mapped[UUID | None]
    correlation_id: Mapped[str]
    decided_at: Mapped[datetime | None]


# ── Visual detection ────────────────────────────────────────────────────────────────────────────
class DetectionSample(IdMixin, CreatedMixin, Base):
    """One expected look at a running print. Coverage counts these."""

    __tablename__ = "ai_detection_samples"
    __table_args__ = (UniqueConstraint("attempt_id", "slot"),)

    attempt_id: Mapped[UUID]
    printer_id: Mapped[UUID] = mapped_column(index=True)
    slot: Mapped[int]  # which sampling interval since 1970, so two loops cannot count one twice
    # How many expected looks this row stands for: more than 1 only for a stretch never run.
    looks: Mapped[int] = mapped_column(default=1)
    sampled_at: Mapped[datetime]  # on the printer's clock, which a recording has of its own
    status: Mapped[str]
    reason: Mapped[str | None]
    frame_key: Mapped[str | None]
    frame_at: Mapped[datetime | None]
    evidence_path: Mapped[str | None]  # relative to the cache folder
    findings: Mapped[dict[str, Any]]  # kind -> confidence, above the sensitivity threshold
    model_version: Mapped[str | None]
    sample_output: Mapped[bool]  # produced by the fake provider
    simulated: Mapped[bool]


class DetectionWatch(IdMixin, CreatedMixin, Base):
    """When the detector was there for one print, to say what it could not see."""

    __tablename__ = "ai_detection_watches"
    __table_args__ = (UniqueConstraint("attempt_id"),)

    attempt_id: Mapped[UUID]
    # On the printer's clock. None: the printer did not say.
    attempt_started_at: Mapped[datetime | None]
    # Real time: these two say whether the detector itself was there.
    seen_running_at: Mapped[datetime]  # the last round that found the print running
    ended_at: Mapped[datetime | None]  # the first round that no longer did


class DetectionReport(IdMixin, CreatedMixin, Base):
    """One incident per attempt and kind; a kind the owner dismissed stays quiet."""

    __tablename__ = "ai_detection_reports"
    __table_args__ = (UniqueConstraint("attempt_id", "kind"),)

    attempt_id: Mapped[UUID]
    kind: Mapped[str]
    incident_id: Mapped[UUID]
    sample_ids: Mapped[list[str]]


# ── Detection trial on stored frames ────────────────────────────────────────────────────────────
class Trial(IdMixin, CreatedMixin, Base):
    __tablename__ = "ai_trials"

    name: Mapped[str]
    status: Mapped[str]  # draft, queued, finished, failed
    job_id: Mapped[UUID | None]
    interval_s: Mapped[int]
    sensitivity: Mapped[str]
    persistence_s: Mapped[int]
    provider_kind: Mapped[str | None]
    model_version: Mapped[str | None]
    result: Mapped[dict[str, Any] | None]


class TrialFrame(IdMixin, CreatedMixin, Base):
    __tablename__ = "ai_trial_frames"
    __table_args__ = (UniqueConstraint("trial_id", "offset_s"),)

    trial_id: Mapped[UUID] = mapped_column(ForeignKey("ai_trials.id", ondelete="CASCADE"))
    offset_s: Mapped[int]
    expected: Mapped[str | None]  # a detection kind, or None for a fine frame
    media_type: Mapped[str]
    path: Mapped[str]
    checked: Mapped[bool | None]  # None until the trial has looked at it
    findings: Mapped[dict[str, Any] | None]
