"""Tables for trials of the detector. Figures are never stored: they are counted from the labels and
scores at every read."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.database import Base, CreatedMixin, IdMixin


class Trial(IdMixin, CreatedMixin, Base):
    """``place`` is empty for a trial of the older routes (``/ai/trials``)."""

    __tablename__ = "ai_trials"
    __table_args__ = (
        # One with a result. Beside it one new one; own pictures wait while a sample trial goes on.
        Index(
            "uq_ai_trials_result", "place", unique=True, postgresql_where=text("place = 'result'")
        ),
        Index("uq_ai_trials_new", "kind", unique=True, postgresql_where=text("place = 'new'")),
    )

    kind: Mapped[str] = mapped_column(default="own")  # contracts.TrialKind
    is_example: Mapped[bool] = mapped_column(default=False)  # came with the demo data
    place: Mapped[str | None]  # result, new

    # Only of the older routes. They go with ``TrialFrame``.
    name: Mapped[str]
    status: Mapped[str]  # draft, queued, finished, failed
    job_id: Mapped[UUID | None]
    interval_s: Mapped[int]
    sensitivity: Mapped[str]
    persistence_s: Mapped[int]
    provider_kind: Mapped[str | None]
    model_version: Mapped[str | None]
    result: Mapped[dict[str, Any] | None]


class TrialPicture(IdMixin, CreatedMixin, Base):
    """Only ``trial_intake.admit`` may add one."""

    __tablename__ = "ai_trial_pictures"
    __table_args__ = (
        UniqueConstraint("trial_id", "sha256"),
        Index("ix_ai_trial_pictures_position", "trial_id", "position"),
    )

    trial_id: Mapped[UUID] = mapped_column(ForeignKey("ai_trials.id", ondelete="CASCADE"))
    position: Mapped[int]
    origin: Mapped[str]  # pictures.PictureOrigin
    label: Mapped[str | None]  # contracts.TrialLabel; None: not labelled
    skipped: Mapped[bool]
    left_out: Mapped[bool]
    # None: the picture doesn't say. It then counts as 30 seconds after the one before it.
    taken_at: Mapped[datetime | None]
    file_name: Mapped[str | None]
    media_type: Mapped[str]
    size_bytes: Mapped[int]
    sha256: Mapped[str]
    pixel_sha256: Mapped[str]
    # Relative to the folder for pictures. None for a sample picture, which comes with the app.
    path: Mapped[str | None]
    # The newest run that was there when it was added: it isn't in that result.
    added_after_run_id: Mapped[UUID | None]
    # The files that were chosen together, until the history has its one line about them.
    upload_id: Mapped[UUID | None]
    # "Remove all" can be undone; the clean-up then deletes the row and its file.
    removed_at: Mapped[datetime | None]


class TrialRun(IdMixin, CreatedMixin, Base):
    """The old one stays until the new one is finished."""

    __tablename__ = "ai_trial_runs"
    __table_args__ = (
        Index(
            "uq_ai_trial_runs_running",
            "trial_id",
            unique=True,
            postgresql_where=text("state = 'running'"),
        ),
    )

    trial_id: Mapped[UUID] = mapped_column(
        ForeignKey("ai_trials.id", ondelete="CASCADE"), index=True
    )
    state: Mapped[str]  # contracts.TrialRunState
    model_version: Mapped[str | None]
    sample: Mapped[bool]
    done: Mapped[int]
    total: Mapped[int]
    stop_reason: Mapped[str | None]  # contracts.MissReason
    job_id: Mapped[UUID | None]
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class TrialScore(Base):
    """What one run said about one picture: a score for every kind, or why there is none."""

    __tablename__ = "ai_trial_scores"

    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("ai_trial_runs.id", ondelete="CASCADE"), primary_key=True
    )
    picture_id: Mapped[UUID] = mapped_column(
        ForeignKey("ai_trial_pictures.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    scores: Mapped[dict[str, Any] | None]
    reason: Mapped[str | None]  # contracts.MissReason


# ── Trials of the older routes ──────────────────────────────────────────────────────────────────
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
