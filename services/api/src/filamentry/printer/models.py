"""Tables owned by the printer module. No other module reads or writes them."""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, ForeignKey, Index, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.clock import utc_now
from filamentry.core.database import Base, CreatedMixin, IdMixin, TimestampMixin, VersionMixin


class Printer(IdMixin, TimestampMixin, Base):
    """One configured printer and its latest stored state. Holds no address, code or serial.

    Without ``VersionMixin``: the observer writes this row every few seconds, and the only thing
    the owner changes (pausing) is a plain state set.
    """

    __tablename__ = "printer_printers"
    __table_args__ = (UniqueConstraint("key"),)

    # Identity, from the provider registry
    key: Mapped[str]
    provider: Mapped[str]
    display_name: Mapped[str]
    simulated: Mapped[bool]
    has_recording_clock: Mapped[bool] = mapped_column(default=False)
    verified_hardware: Mapped[bool]
    capabilities: Mapped[dict[str, Any]]
    configured: Mapped[bool] = mapped_column(default=True)

    # Owner control: stops looking, never touches the printer. Read ``paused``, which ends by
    # itself at ``paused_until`` (real time; None: until the owner turns it on).
    paused_by_owner: Mapped[bool] = mapped_column("paused", default=False)
    paused_until: Mapped[datetime | None]

    # Clock of a simulated printer: "now" is clock_at + the wall time since clock_wall_at.
    clock_at: Mapped[datetime | None]
    clock_wall_at: Mapped[datetime | None]
    provider_state: Mapped[dict[str, Any]] = mapped_column(default=dict)

    # Connection
    watch_started_at: Mapped[datetime | None]
    last_contact_at: Mapped[datetime | None]
    last_success_at: Mapped[datetime | None]
    last_error: Mapped[str | None]
    last_error_at: Mapped[datetime | None]
    consecutive_failures: Mapped[int] = mapped_column(default=0)
    reconnect_count: Mapped[int] = mapped_column(default=0)
    retry_after: Mapped[datetime | None]
    # The camera backs off on its own: losing one stream must not slow the other.
    camera_failures: Mapped[int] = mapped_column(default=0)
    camera_retry_after: Mapped[datetime | None]
    diagnostics: Mapped[list[str]] = mapped_column(default=list)

    # Latest value per signal: {name: {value, observed_at, reported}}
    signals: Mapped[dict[str, Any]] = mapped_column(default=dict)
    # Only moves forward: older observations are ignored.
    last_observed_at: Mapped[datetime | None]

    # Camera
    camera_missing: Mapped[bool] = mapped_column(default=False)
    frame_key: Mapped[str | None]
    frame_key_since: Mapped[datetime | None]

    # Outage tracking, one pair per stream
    telemetry_good_at: Mapped[datetime | None]
    telemetry_good_since: Mapped[datetime | None]
    telemetry_outage_open: Mapped[bool] = mapped_column(default=False)
    camera_good_at: Mapped[datetime | None]
    camera_good_since: Mapped[datetime | None]
    camera_outage_open: Mapped[bool] = mapped_column(default=False)

    @hybrid_property
    def paused(self) -> bool:
        """Whether watching is paused now."""
        is_over = self.paused_until is not None and self.paused_until <= utc_now()

        return self.paused_by_owner and not is_over

    @paused.inplace.setter
    def _set_paused(self, paused: bool) -> None:
        self.paused_by_owner = paused

    @paused.inplace.expression
    @classmethod
    def _stored_paused(cls) -> ColumnElement[bool]:
        """Only for storing it. A query that needs the present state has to compare the time."""
        return cls.paused_by_owner.expression


class Observation(IdMixin, CreatedMixin, Base):
    """The bounded time series. ``observation_key`` makes redelivery a no-op."""

    __tablename__ = "printer_observations"
    __table_args__ = (
        UniqueConstraint("printer_id", "observation_key"),
        Index("ix_printer_observations_printer_id_observed_at", "printer_id", "observed_at"),
    )

    printer_id: Mapped[UUID] = mapped_column(ForeignKey("printer_printers.id"))
    observation_key: Mapped[str]
    observed_at: Mapped[datetime]
    status: Mapped[str | None]
    raw_status: Mapped[str | None]
    progress_pct: Mapped[float | None]
    remaining_s: Mapped[int | None]
    nozzle_c: Mapped[float | None]
    bed_c: Mapped[float | None]
    job_external_id: Mapped[str | None]


class Frame(IdMixin, Base):
    """A camera picture in the cache volume: the newest one and a short evidence buffer."""

    __tablename__ = "printer_frames"
    __table_args__ = (
        Index("ix_printer_frames_printer_id_received_at", "printer_id", "received_at"),
    )

    printer_id: Mapped[UUID] = mapped_column(ForeignKey("printer_printers.id"))
    frame_key: Mapped[str]
    received_at: Mapped[datetime]
    device_time: Mapped[datetime | None]
    media_type: Mapped[str]
    file_name: Mapped[str]
    simulated: Mapped[bool]


class Job(IdMixin, CreatedMixin, Base):
    """A job as the printer named it. Its external ID can be missing or used again."""

    __tablename__ = "printer_jobs"
    __table_args__ = (
        Index(
            "uq_printer_jobs_identity",
            "printer_id",
            "external_id",
            "occurrence",
            unique=True,
            postgresql_where=text("external_id IS NOT NULL"),
        ),
        Index("ix_printer_jobs_printer_id_last_seen_at", "printer_id", "last_seen_at"),
    )

    printer_id: Mapped[UUID] = mapped_column(ForeignKey("printer_printers.id"))
    external_id: Mapped[str | None]
    occurrence: Mapped[int]
    # The provider's own count, see ``PrinterObservation.print_number``.
    print_number: Mapped[int | None]
    label: Mapped[str | None]
    nominal_duration_s: Mapped[int | None]
    payload_sha256: Mapped[str | None]
    # The slots it prints from, as the printer said. None: it didn't say.
    channels: Mapped[list[int] | None] = mapped_column(JSONB(none_as_null=True))
    first_seen_at: Mapped[datetime]
    last_seen_at: Mapped[datetime]
    last_state: Mapped[str]
    last_progress_pct: Mapped[float | None]
    derived_start_at: Mapped[datetime | None]
    expected_finish_at: Mapped[datetime | None]


class Attempt(IdMixin, TimestampMixin, VersionMixin, Base):
    """One real try: observed, logged by hand or imported."""

    __tablename__ = "printer_attempts"
    __table_args__ = (
        # One open observed attempt per printer; a manual one may overlap until merged.
        Index(
            "uq_printer_attempts_open_observed",
            "printer_id",
            unique=True,
            postgresql_where=text(
                "state = 'running' AND observed_job_id IS NOT NULL AND merged_into_id IS NULL"
            ),
        ),
        Index("uq_printer_attempts_planned_run_id", "planned_run_id", unique=True),
        Index("ix_printer_attempts_printer_id_state", "printer_id", "state"),
    )

    printer_id: Mapped[UUID | None] = mapped_column(ForeignKey("printer_printers.id"))
    observed_job_id: Mapped[UUID | None] = mapped_column(ForeignKey("printer_jobs.id"), index=True)
    origin: Mapped[str]
    state: Mapped[str]
    label: Mapped[str | None]
    simulated: Mapped[bool] = mapped_column(default=False)

    # Cross-module references, checked through the owning module.
    plate_id: Mapped[UUID | None]
    planned_run_id: Mapped[UUID | None]
    photo_file_id: Mapped[UUID | None]
    photo_media_type: Mapped[str | None]

    # When it ran. An end that nobody saw lies between last seen printing (ended_after) and the
    # first report after it (ended_by). Both are the same moment when the end was seen.
    started_at: Mapped[datetime | None]
    ended_after: Mapped[datetime | None]
    ended_by: Mapped[datetime | None]
    elapsed_s: Mapped[int | None]
    joined_late: Mapped[bool] = mapped_column(default=False)
    possible_duplicate: Mapped[bool] = mapped_column(default=False)
    closed_by_owner: Mapped[bool] = mapped_column(default=False)
    reported_to_library: Mapped[bool] = mapped_column(default=False)
    merged_into_id: Mapped[UUID | None] = mapped_column(ForeignKey("printer_attempts.id"))
    # False: ``AttemptContentRow`` lists only what is known to have been on the plate, if anything.
    contents_known: Mapped[bool] = mapped_column(default=False)

    # Confirmed by the owner
    notes: Mapped[str | None] = mapped_column(Text)
    usage_confirmed: Mapped[bool] = mapped_column(default=False)
    settlement_complete: Mapped[bool] = mapped_column(default=False)
    settlement_number: Mapped[int | None]
    usage_lines: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    # Grams of imported history only: they never touch a spool.
    history_grams: Mapped[Decimal | None]


class AttemptContentRow(Base):
    __tablename__ = "printer_attempt_contents"

    attempt_id: Mapped[UUID] = mapped_column(
        ForeignKey("printer_attempts.id", ondelete="CASCADE"), primary_key=True
    )
    revision_id: Mapped[UUID] = mapped_column(primary_key=True)
    # The names at that time, for when the model is deleted for good.
    model_name: Mapped[str | None]
    part_name: Mapped[str | None]
    revision_label: Mapped[str | None]
    copies: Mapped[int]
    good: Mapped[int | None]
    failed: Mapped[int | None]
    fit: Mapped[str | None]


class Match(IdMixin, CreatedMixin, Base):
    """Why an attempt is linked to a plate, or said to be outside the library. Undoable."""

    __tablename__ = "printer_matches"
    __table_args__ = (
        Index(
            "uq_printer_matches_active",
            "attempt_id",
            unique=True,
            postgresql_where=text("undone_at IS NULL"),
        ),
    )

    attempt_id: Mapped[UUID] = mapped_column(ForeignKey("printer_attempts.id"))
    plate_id: Mapped[UUID | None]
    method: Mapped[str]
    evidence: Mapped[dict[str, Any]] = mapped_column(default=dict)
    confirmed_by: Mapped[str]
    undone_at: Mapped[datetime | None]
