"""The planner's tables beside the planning list: plans, calculations, the draft and pieces.

As in ``models.py``: nothing here says what is free, how far a project is, the status of a row or
when a print is expected now. That is worked out at every read. Attempts, parts, revisions, plates,
spools and estimates belong to other modules, so they are plain IDs. Unknown is NULL.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.clock import utc_now
from filamentry.core.database import Base, CreatedMixin, IdMixin, TimestampMixin, VersionMixin

DRAFT_ID = 1

_JSON_LIST = JSONB(none_as_null=True)
_PROJECT = "planner_projects.id"
_PROJECT_PLATE = "planner_project_plates.id"
_RUN = "planner_runs.id"
_PLAN = "planner_plans.id"


# --- Projects: order, revisions, pieces and fit ---------------------------------------------------


class PlateLinkRow(IdMixin, CreatedMixin, Base):
    """One plate of a project is printed after another one ("Prints after").

    A fit check is the same with waiting, and always has a row of the kind "order" beside it:
    turning the check off leaves the order.
    """

    __tablename__ = "planner_plate_links"
    __table_args__ = (
        UniqueConstraint("before_id", "after_id", "kind"),
        CheckConstraint("before_id <> after_id", name="two_plates"),
        CheckConstraint("kind IN ('order', 'fit')", name="kind_known"),
    )

    before_id: Mapped[UUID] = mapped_column(ForeignKey(_PROJECT_PLATE, ondelete="CASCADE"))
    after_id: Mapped[UUID] = mapped_column(
        ForeignKey(_PROJECT_PLATE, ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(5))


class ProjectRevisionRow(IdMixin, TimestampMixin, Base):
    """What the owner said about one revision in one project, once for all its prints."""

    __tablename__ = "planner_project_revisions"
    __table_args__ = (UniqueConstraint("project_id", "revision_id"),)

    project_id: Mapped[UUID] = mapped_column(ForeignKey(_PROJECT, ondelete="CASCADE"))
    revision_id: Mapped[UUID]
    # "Keep" or "Print it again". NULL: not answered, or never asked.
    counts: Mapped[bool | None]
    # "Print revision 1 anyway", although another one is in use.
    may_be_printed: Mapped[bool] = mapped_column(default=False)
    # Whether good pieces from before this project count. It also goes for older prints that are
    # confirmed, or get their contents, later. NULL: not answered, or never asked.
    uses_printed_before: Mapped[bool | None]


class PieceRow(IdMixin, CreatedMixin, Base):
    """A printed piece that counts for this project, whatever the project of its print is.

    A piece counts for at most one project, also a finished or stopped one. A good piece without a
    row counts for the project of its planned print.
    """

    __tablename__ = "planner_pieces"
    __table_args__ = (
        UniqueConstraint("attempt_id", "revision_id", "piece_number"),
        CheckConstraint("piece_number >= 1", name="counted_from_one"),
        CheckConstraint("reason IN ('planned', 'printed_before', 'moved')", name="reason_known"),
    )

    attempt_id: Mapped[UUID]
    revision_id: Mapped[UUID]
    # Among the good copies of this revision in that print.
    piece_number: Mapped[int]
    project_id: Mapped[UUID] = mapped_column(ForeignKey(_PROJECT, ondelete="CASCADE"), index=True)
    reason: Mapped[str] = mapped_column(String(14))


class FitAnswerRow(IdMixin, TimestampMixin, Base):
    """What the owner said about the fit of one part on one print. The last answer counts."""

    __tablename__ = "planner_fit_answers"
    __table_args__ = (
        UniqueConstraint("run_id", "part_id"),
        CheckConstraint("answer IN ('fits', 'does_not_fit', 'not_sure')", name="answer_known"),
        CheckConstraint("reason IS NULL OR answer = 'does_not_fit'", name="reason_without_fit"),
    )

    project_id: Mapped[UUID] = mapped_column(ForeignKey(_PROJECT, ondelete="CASCADE"), index=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey(_RUN, ondelete="CASCADE"))
    part_id: Mapped[UUID]
    revision_id: Mapped[UUID]
    answer: Mapped[str] = mapped_column(String(12))
    # A ``FitReason`` of the library.
    reason: Mapped[str | None] = mapped_column(String(30))
    note: Mapped[str | None]
    photo_id: Mapped[UUID | None]
    # "New version ready by". NULL: nobody knows, so what waits for it has no times.
    new_version_at: Mapped[datetime | None]
    # Without a schedule, remember which figures were current at the failed fit check.
    failed_estimate_id: Mapped[UUID | None]


class ApprovalRow(IdMixin, Base):
    """The owner's OK for another filament than the plate's, for one planned print and colour.

    Another copy or a second try asks again.
    """

    __tablename__ = "planner_approvals"
    __table_args__ = (
        UniqueConstraint("run_id", "channel"),
        # A colour that nobody knows is no choice.
        CheckConstraint("material IS NOT NULL OR colour_name IS NOT NULL", name="names_a_filament"),
    )

    run_id: Mapped[UUID] = mapped_column(ForeignKey(_RUN, ondelete="CASCADE"))
    channel: Mapped[int]
    material: Mapped[str | None]
    colour_name: Mapped[str | None]
    # The figures for that filament, which ``imports`` keeps, typed or from a file. NULL: none yet,
    # so the print can't be planned.
    estimate_id: Mapped[UUID | None]
    approved_at: Mapped[datetime] = mapped_column(default=utc_now)


# --- The draft ------------------------------------------------------------------------------------


class DraftRow(TimestampMixin, VersionMixin, Base):
    """The one draft, the same on every device. Its version goes up with every change.

    It is made with the first change. Emptying it keeps the row, so a version never comes back.
    """

    __tablename__ = "planner_draft"
    __table_args__ = (CheckConstraint(f"id = {DRAFT_ID}", name="only_one"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)


class DraftChangeRow(Base):
    """One value that differs from the accepted plan. Per field the last change counts."""

    __tablename__ = "planner_draft_changes"

    # ``plan_contracts.draft_field``.
    field: Mapped[str] = mapped_column(String(120), primary_key=True)
    kind: Mapped[str] = mapped_column(String(14))
    # NULL: about the whole plan. A stopped project's changes stay, and don't take part.
    project_id: Mapped[UUID | None] = mapped_column(ForeignKey(_PROJECT, ondelete="CASCADE"))
    value: Mapped[dict[str, Any]]
    changed_at: Mapped[datetime] = mapped_column(default=utc_now)


# --- Plans and calculations -----------------------------------------------------------------------


class CalculationRow(IdMixin, TimestampMixin, Base):
    """One calculation of a proposal, or of the three night plans. Previews are never stored."""

    __tablename__ = "planner_calculations"
    __table_args__ = (
        # A new one replaces the busy one in the same transaction.
        Index(
            "uq_planner_calculations_busy",
            "kind",
            unique=True,
            postgresql_where=text("state IN ('waiting', 'running')"),
        ),
        CheckConstraint("kind IN ('proposal', 'nights')", name="kind_known"),
        CheckConstraint(
            "state IN ('waiting', 'running', 'done', 'cancelled', 'replaced', 'failed')",
            name="state_known",
        ),
        CheckConstraint("(state = 'done') = (outcome IS NOT NULL)", name="done_has_an_outcome"),
        CheckConstraint("limit_s > 0", name="has_a_limit"),
    )

    kind: Mapped[str] = mapped_column(String(10))
    state: Mapped[str] = mapped_column(String(10), default="waiting")
    # What was asked: the cause, and what differs from the accepted plan plus the draft.
    request: Mapped[dict[str, Any]]
    # The fingerprint of ``PlanBasis``. NULL: it hasn't read its input yet.
    input_fingerprint: Mapped[str | None]
    limit_s: Mapped[int]
    job_id: Mapped[UUID | None]
    started_at: Mapped[datetime | None]
    ended_at: Mapped[datetime | None]
    steps: Mapped[int | None]
    # The clock ended the search before its steps did: another run could give another plan.
    stopped_by_clock: Mapped[bool] = mapped_column(default=False)
    outcome: Mapped[str | None] = mapped_column(String(20))
    # What the outcome tells, such as the rule that can't be kept, or the three night plans.
    result: Mapped[dict[str, Any] | None]


class PlanRow(IdMixin, CreatedMixin, Base):
    """A proposal, the accepted plan or an earlier version. What it holds never changes."""

    __tablename__ = "planner_plans"
    __table_args__ = (
        Index(
            "uq_planner_plans_accepted",
            "state",
            unique=True,
            postgresql_where=text("state = 'accepted'"),
        ),
        Index(
            "uq_planner_plans_proposal",
            "state",
            unique=True,
            postgresql_where=text("state = 'proposal'"),
        ),
        UniqueConstraint("number"),
        CheckConstraint(
            "state IN ('proposal', 'accepted', 'turned_down', 'replaced', 'undone', 'finished',"
            " 'removed')",
            name="state_known",
        ),
        # A replaced plan can have been a proposal: its old address leads to the newest one.
        CheckConstraint(
            "CASE state WHEN 'proposal' THEN number IS NULL WHEN 'turned_down' THEN number IS NULL"
            " WHEN 'replaced' THEN true ELSE number IS NOT NULL END",
            name="accepted_has_a_number",
        ),
        CheckConstraint("(number IS NULL) = (accepted_at IS NULL)", name="accepted_has_a_time"),
        CheckConstraint(
            "(state IN ('proposal', 'accepted')) = (closed_at IS NULL)", name="closed_has_a_time"
        ),
        CheckConstraint("number >= 1", name="counted_from_one"),
    )

    state: Mapped[str] = mapped_column(String(12), default="proposal")
    # Only of accepted plans. The number of an undone one isn't used again.
    number: Mapped[int | None]
    is_demo: Mapped[bool]
    # On the clock of the app, like every ``created_at``. Its prints are on the planner's clock.
    accepted_at: Mapped[datetime | None]
    closed_at: Mapped[datetime | None]
    # The accepted plan when this one was made. NULL: there was none.
    previous_plan_id: Mapped[UUID | None] = mapped_column(ForeignKey(_PLAN))
    calculation_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("planner_calculations.id", ondelete="SET NULL")
    )

    # A list of ``Cause``. The first one is the title.
    causes: Mapped[list[dict[str, Any]]] = mapped_column(_JSON_LIST)
    about_project_id: Mapped[UUID | None]
    about_plate_id: Mapped[UUID | None]
    first_project_id: Mapped[UUID | None]
    is_proven: Mapped[bool]

    # --- What it was calculated from ---
    basis_fingerprint: Mapped[str]
    basis: Mapped[dict[str, Any]]
    # ``PlannerSettings.version`` then. ``preferences.leftovers_go_first`` compares it: accepting a
    # plan made after "Avoid small leftovers" was switched on ends that exception.
    settings_version: Mapped[int]
    # Those settings: hours, rules and spare.
    settings: Mapped[dict[str, Any]]
    draft_version: Mapped[int]
    # As ``NewPlan.draft``. The pins of a plan stand only here.
    draft: Mapped[dict[str, Any]]
    # Of a column of "Fastest or quieter nights": accepting saves them as rules.
    night_switches: Mapped[dict[str, Any] | None]
    # What accepting changed besides, as it was before: rules, fit answers, projects. For Undo.
    # NULL: it was never accepted.
    before_accepting: Mapped[dict[str, Any] | None]

    # --- Its totals. NULL: unknown ---
    plates_planned: Mapped[int]
    plates_total: Mapped[int]
    reserved_g: Mapped[Decimal]
    print_s: Mapped[int | None]
    swap_s: Mapped[int | None]
    waiting_s: Mapped[int | None]
    visits: Mapped[int | None]
    night_ends: Mapped[int | None]
    spool_loads: Mapped[int | None]
    last_print_ends_at: Mapped[datetime | None]
    off_bed_at: Mapped[datetime | None]
    fastest_ends_at: Mapped[datetime | None]
    fastest_visits: Mapped[int | None]


class PlanRunRow(IdMixin, Base):
    """One planned print in one plan: its place and times, or why it is left out.

    Versions are kept forever, so this has its own copy of what the print was. ``run_id`` is no
    foreign key: a print that is taken off the planning list stays in the versions.
    """

    __tablename__ = "planner_plan_runs"
    __table_args__ = (
        UniqueConstraint("plan_id", "run_id"),
        UniqueConstraint("plan_id", "place"),
        CheckConstraint("place >= 1", name="counted_from_one"),
        CheckConstraint("(place IS NULL) = (left_out_by IS NOT NULL)", name="has_a_place_or_not"),
        CheckConstraint("left_out_by IN ('owner', 'planner')", name="left_out_by_known"),
        # The owner needs no reason, the planner always has one.
        CheckConstraint(
            "coalesce(left_out_by = 'planner', false) = (left_out_reason IS NOT NULL)",
            name="planner_has_a_reason",
        ),
    )

    plan_id: Mapped[UUID] = mapped_column(ForeignKey(_PLAN, ondelete="CASCADE"))
    run_id: Mapped[UUID] = mapped_column(index=True)
    plate_id: Mapped[UUID]
    project_id: Mapped[UUID | None]
    copy_number: Mapped[int]
    try_number: Mapped[int]
    is_demo: Mapped[bool]

    # Counted over the plates of all projects, started ones included.
    place: Mapped[int | None]
    had_started: Mapped[bool] = mapped_column(default=False)
    # As planned; for one that had started, as it was. NULL: no clock times.
    starts_at: Mapped[datetime | None]
    ends_at: Mapped[datetime | None]
    off_bed_at: Mapped[datetime | None]

    # The figures it was planned with, to compare with what the print really used.
    estimate_id: Mapped[UUID | None]
    estimate_state: Mapped[str | None] = mapped_column(String(20))
    is_placeholder: Mapped[bool] = mapped_column(default=False)
    duration_s: Mapped[int | None]

    left_out_by: Mapped[str | None] = mapped_column(String(7))
    left_out_reason: Mapped[str | None] = mapped_column(String(24))
    # The numbers of that reason: spool, needed and short grams, the plate it waits for.
    left_out_facts: Mapped[dict[str, Any] | None]


class PlanLineRow(IdMixin, Base):
    """One colour of a planned print: the spool, the slot and the grams."""

    __tablename__ = "planner_plan_lines"
    __table_args__ = (
        UniqueConstraint("plan_run_id", "channel"),
        CheckConstraint("reserved_g >= 0", name="reserve_not_negative"),
        CheckConstraint("estimate_g >= 0", name="estimate_not_negative"),
        # Nothing is held without a spool to hold it on.
        CheckConstraint("reserved_g IS NULL OR spool_id IS NOT NULL", name="held_on_a_spool"),
    )

    plan_run_id: Mapped[UUID] = mapped_column(
        ForeignKey("planner_plan_runs.id", ondelete="CASCADE")
    )
    channel: Mapped[int]
    spool_id: Mapped[UUID | None]
    slot: Mapped[int | None]
    takes_out_spool_id: Mapped[UUID | None]
    estimate_g: Mapped[Decimal | None]
    # With the spare: what accepting holds. ``spools`` alone says what is held now.
    reserved_g: Mapped[Decimal | None]
    waste_missing: Mapped[bool] = mapped_column(default=False)


# --- While the plan runs --------------------------------------------------------------------------


class VisitAnswerRow(IdMixin, TimestampMixin, Base):
    """What the owner said about a visit that was missed. The next missed one asks again."""

    __tablename__ = "planner_visit_answers"
    __table_args__ = (
        UniqueConstraint("plan_id", "run_id", "planned_at"),
        CheckConstraint("answer IN ('started', 'not_started', 'seen')", name="answer_known"),
    )

    plan_id: Mapped[UUID] = mapped_column(ForeignKey(_PLAN, ondelete="CASCADE"))
    run_id: Mapped[UUID] = mapped_column(ForeignKey(_RUN, ondelete="CASCADE"))
    # The start that was expected at that visit, which names the visit.
    planned_at: Mapped[datetime]
    answer: Mapped[str] = mapped_column(String(11))


class ReminderRow(IdMixin, CreatedMixin, Base):
    """ "Remind me after Frame": to weigh a spool once this print has ended.

    It is about a planned print, which often hasn't started yet, or about a print that is no plate
    of the plan.
    """

    __tablename__ = "planner_reminders"
    __table_args__ = (
        UniqueConstraint("run_id", "spool_id"),
        UniqueConstraint("attempt_id", "spool_id"),
        CheckConstraint("(run_id IS NULL) <> (attempt_id IS NULL)", name="about_one_print"),
        CheckConstraint("(done_at IS NULL) = (done_how IS NULL)", name="done_has_a_reason"),
        CheckConstraint("done_how IN ('weighed', 'confirmed')", name="done_how_known"),
    )

    run_id: Mapped[UUID | None] = mapped_column(ForeignKey(_RUN, ondelete="CASCADE"))
    attempt_id: Mapped[UUID | None]
    spool_id: Mapped[UUID]
    # NULL: that print hasn't ended yet.
    raised_at: Mapped[datetime | None]
    done_at: Mapped[datetime | None]
    done_how: Mapped[str | None] = mapped_column(String(9))


class SeenNoteRow(IdMixin, CreatedMixin, Base):
    """A note that comes once was answered (``SeenNote``)."""

    __tablename__ = "planner_seen_notes"
    __table_args__ = (UniqueConstraint("note", "key"),)

    note: Mapped[str] = mapped_column(String(24))
    key: Mapped[str] = mapped_column(String(120))
