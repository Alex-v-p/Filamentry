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
    # Why the last look failed, as a code. None: it didn't.
    last_problem: Mapped[str | None]
    camera_last_problem: Mapped[str | None]
    # The last time each answered at all, also with something that couldn't be read.
    status_last_contact_at: Mapped[datetime | None]
    camera_last_contact_at: Mapped[datetime | None]
    # How many planned tries in a row found no free connection: they come further and further apart.
    full_tries: Mapped[int] = mapped_column(default=0)
    # "Try now": one look beside the planned ones.
    look_now_at: Mapped[datetime | None]
    # Since the last picture that could be read.
    unreadable_frames: Mapped[int] = mapped_column(default=0)
    # When a page last asked for a picture. Without a viewer the app fetches fewer of them.
    picture_wanted_at: Mapped[datetime | None]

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


class Stretch(IdMixin, CreatedMixin, Base):
    """A time in which something was different: no status, no picture, paused, not watched.

    One row per gap, written when it begins and extended while it lasts, so a restart or a second
    look adds none. Never pruned with the observations.
    """

    __tablename__ = "printer_stretches"
    __table_args__ = (
        UniqueConstraint("printer_id", "kind", "began_at"),
        Index("ix_printer_stretches_attempt_id_began_at", "attempt_id", "began_at"),
        # Every look asks for the ones that still go on.
        Index("ix_printer_stretches_open", "printer_id", postgresql_where=text("ended_at IS NULL")),
    )

    printer_id: Mapped[UUID] = mapped_column(ForeignKey("printer_printers.id"))
    attempt_id: Mapped[UUID | None] = mapped_column(ForeignKey("printer_attempts.id"))
    kind: Mapped[str]
    began_at: Mapped[datetime]
    # None: it still goes on.
    ended_at: Mapped[datetime | None]
    # What was read before and after it, for a sudden change or an error code.
    values: Mapped[dict[str, Any]] = mapped_column(default=dict)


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
    # How far the print was at the last look, calculated from the printer's total and time left.
    last_elapsed_s: Mapped[int | None]
    expected_finish_at: Mapped[datetime | None]


class Attempt(IdMixin, TimestampMixin, VersionMixin, Base):
    """One real try: observed, logged by hand or imported."""

    plan_changed_at_start = False  # transient, returned with the save receipt only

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
    # Whether it is a demo print. Decided once, when the record is made (``print_kind``), and it
    # stays that, whatever the source or the model of the print is later.
    simulated: Mapped[bool] = mapped_column(default=False)
    # Logged while the recorded demo was the source: the moment on the clock of the recording, which
    # places it in the plan. ``created_at`` is the real time.
    logged_on_recording_at: Mapped[datetime | None]

    # A model-only log does not imply a revision or a piece count.
    logged_model_id: Mapped[UUID | None]
    outside_plan: Mapped[bool] = mapped_column(default=False, server_default=text("false"))

    # Cross-module references, checked through the owning module.
    plate_id: Mapped[UUID | None] = mapped_column(index=True)
    planned_run_id: Mapped[UUID | None]
    photo_file_id: Mapped[UUID | None]
    photo_media_type: Mapped[str | None]

    # When it ran. An end that nobody saw lies between last seen printing (ended_after) and the
    # first report after it (ended_by). Both are the same moment when the end was seen. Logged
    # without an end, it only has the moment of logging as ``ended_by``.
    started_at: Mapped[datetime | None]
    ended_after: Mapped[datetime | None]
    ended_by: Mapped[datetime | None]
    elapsed_s: Mapped[int | None]
    # How the start is known, and the last moment before it when it is a range.
    start_is: Mapped[str | None]
    started_after: Mapped[datetime | None]
    joined_late: Mapped[bool] = mapped_column(default=False)
    possible_duplicate: Mapped[bool] = mapped_column(default=False)
    reported_to_library: Mapped[bool] = mapped_column(default=False)
    merged_into_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("printer_attempts.id"), index=True
    )
    # False: ``AttemptContentRow`` lists only what is known to have been on the plate, if anything.
    contents_known: Mapped[bool] = mapped_column(default=False)
    # The last live picture of this print, kept as long as the print.
    kept_picture_name: Mapped[str | None]
    kept_picture_media_type: Mapped[str | None]
    kept_picture_at: Mapped[datetime | None]

    # Only a print logged by hand: hidden, never erased. ``removed_from_run_id`` is the planned
    # print it had, for putting it back.
    removed_at: Mapped[datetime | None]
    removed_from_run_id: Mapped[UUID | None]
    # "Later" folds the form on every device.
    form_folded_at: Mapped[datetime | None]

    # Confirmed by the owner. ``state`` stays what the printer said; for a print logged by hand it
    # follows this. ``results.outcome_of`` says which of the two counts.
    owner_result: Mapped[str | None]
    confirmed_at: Mapped[datetime | None]
    # A result that was saved but isn't counted: a ``waiting.WaitingForm``, and why it waits. It
    # booked nothing, and nothing of it is in the fields below.
    waiting_result: Mapped[dict[str, Any] | None]
    waiting_because: Mapped[str | None]
    # The slicer's figures when the print started: ``start_estimates.StartEstimate`` per colour.
    # Written once, so a later estimate never replaces them. None: not linked to a plate.
    start_estimates: Mapped[list[Any] | None] = mapped_column(JSONB(none_as_null=True))
    notes: Mapped[str | None] = mapped_column(Text)
    usage_confirmed: Mapped[bool] = mapped_column(default=False)
    settlement_complete: Mapped[bool] = mapped_column(default=False)
    settlement_number: Mapped[int | None]
    usage_lines: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    # Only a print logged by hand: what the owner had said about the slots when naming its spools
    # (``spools.KnownContent``). Those spools are the answer for all of it.
    known_when_named: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    # Grams of imported history only: they never touch a spool.
    history_grams: Mapped[Decimal | None]


class AttemptContentRow(Base):
    __tablename__ = "printer_attempt_contents"

    attempt_id: Mapped[UUID] = mapped_column(
        ForeignKey("printer_attempts.id", ondelete="CASCADE"), primary_key=True
    )
    revision_id: Mapped[UUID] = mapped_column(primary_key=True, index=True)
    # The names at that time, for when the model is deleted for good.
    model_name: Mapped[str | None]
    part_name: Mapped[str | None]
    revision_label: Mapped[str | None]
    copies: Mapped[int]
    good: Mapped[int | None]
    failed: Mapped[int | None]
    fit: Mapped[str | None]
    # The fit of the revision before this print's verdict, for taking that back.
    fit_before: Mapped[str | None]


class AttemptSlot(Base):
    """A slot that the printer reported in use during a print."""

    __tablename__ = "printer_attempt_slots"

    attempt_id: Mapped[UUID] = mapped_column(
        ForeignKey("printer_attempts.id", ondelete="CASCADE"), primary_key=True
    )
    channel: Mapped[int] = mapped_column(primary_key=True)
    first_seen_at: Mapped[datetime]
    last_seen_at: Mapped[datetime]


class AttemptJob(CreatedMixin, Base):
    """An earlier job of a print that the printer reported twice and the owner merged.

    ``Attempt.observed_job_id`` is the newest one.
    """

    __tablename__ = "printer_attempt_jobs"

    attempt_id: Mapped[UUID] = mapped_column(
        ForeignKey("printer_attempts.id", ondelete="CASCADE"), primary_key=True
    )
    job_id: Mapped[UUID] = mapped_column(ForeignKey("printer_jobs.id"), primary_key=True)


class PrintPair(CreatedMixin, Base):
    """The owner said that these two are different prints, so the question is never asked again."""

    __tablename__ = "printer_print_pairs"

    # In ID order, so a pair has one row whichever of the two was open.
    first_id: Mapped[UUID] = mapped_column(
        ForeignKey("printer_attempts.id", ondelete="CASCADE"), primary_key=True
    )
    second_id: Mapped[UUID] = mapped_column(
        ForeignKey("printer_attempts.id", ondelete="CASCADE"), primary_key=True
    )


class UndoStep(IdMixin, CreatedMixin, Base):
    """What one act of the owner changed about prints, so that all of it can be taken back.

    ``before`` holds a ``undo_steps.Snapshot`` per print. ``after`` has what the act left behind:
    when a print is different by now, nothing is taken back.
    """

    __tablename__ = "printer_undo_steps"

    kind: Mapped[str]
    # Its entry in the history.
    event_id: Mapped[UUID | None] = mapped_column(index=True)
    before: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    after: Mapped[dict[str, Any]]
    undone_at: Mapped[datetime | None]


class LoosePhoto(IdMixin, CreatedMixin, Base):
    """A photo that was uploaded in a form that isn't saved yet."""

    __tablename__ = "printer_loose_photos"

    file_id: Mapped[UUID]
    media_type: Mapped[str]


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
