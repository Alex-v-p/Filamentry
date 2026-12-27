"""Tables for watching prints: settings, looks, and the pictures the owner asked to save."""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, ForeignKey, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.database import (
    Base,
    CreatedMixin,
    IdMixin,
    TimestampMixin,
    VersionMixin,
)


# ── Settings ────────────────────────────────────────────────────────────────────────────────────
class DetectionSettings(VersionMixin, TimestampMixin, Base):
    """One row. Without it the start values count."""

    __tablename__ = "ai_detection_settings"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    sensitivity: Mapped[str]
    persistence_s: Mapped[int]
    keep_recent_s: Mapped[int]


class DetectionSwitch(VersionMixin, TimestampMixin, Base):
    """On or off per source: the recorded demo and an own printer never share it."""

    __tablename__ = "ai_detection_switches"

    source: Mapped[str] = mapped_column(primary_key=True)  # contracts.DetectionSource
    is_on: Mapped[bool]
    changed_at: Mapped[datetime]
    # The finished trial it was turned on with and the model of that trial. They stay after the
    # trial is deleted.
    trial_id: Mapped[UUID | None]
    trial_model: Mapped[str | None]


class DetectionChange(IdMixin, CreatedMixin, Base):
    """Checking stopped or went on during a print."""

    __tablename__ = "ai_detection_changes"
    __table_args__ = (UniqueConstraint("attempt_id", "at"),)

    attempt_id: Mapped[UUID]
    at: Mapped[datetime]  # on the printer's clock
    stopped_by: Mapped[str | None]  # contracts.MissReason; None: checking goes on


# ── Looks at a print ────────────────────────────────────────────────────────────────────────────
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
    # Every kind with its score, also below the limit. None: not checked.
    scores: Mapped[dict[str, Any] | None]
    # The kinds at or above the limit that was in use at that moment.
    reached: Mapped[list[str] | None]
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


# ── "Save pictures of my next print" ────────────────────────────────────────────────────────────
class SavedPrint(IdMixin, VersionMixin, TimestampMixin, Base):
    __tablename__ = "ai_saved_prints"
    __table_args__ = (
        # One at a time.
        Index(
            "uq_ai_saved_prints_open",
            "printer_id",
            unique=True,
            postgresql_where=text("state IN ('waiting', 'saving')"),
        ),
    )

    printer_id: Mapped[UUID]
    # None while it waits for the next print.
    attempt_id: Mapped[UUID | None]
    state: Mapped[str]  # contracts.SavedPrintState
    max_bytes: Mapped[int] = mapped_column(BigInteger)
    last_day: Mapped[date]
    started_at: Mapped[datetime | None]
    ended_at: Mapped[datetime | None]


class SavedPicture(IdMixin, CreatedMixin, Base):
    __tablename__ = "ai_saved_pictures"
    __table_args__ = (UniqueConstraint("saved_print_id", "sha256"),)

    saved_print_id: Mapped[UUID] = mapped_column(
        ForeignKey("ai_saved_prints.id", ondelete="CASCADE")
    )
    origin: Mapped[str]  # pictures.PictureOrigin
    taken_at: Mapped[datetime]
    media_type: Mapped[str]
    size_bytes: Mapped[int]
    sha256: Mapped[str]
    path: Mapped[str]  # relative to the folder for pictures
