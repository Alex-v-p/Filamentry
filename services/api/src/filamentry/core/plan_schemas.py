"""The answers of ``core/plan_port.py`` as the routes of the asking modules return them.

One shape per fact on every page. Null is always unknown, or doesn't apply where the field says so.
Codes and numbers only: the page makes the words.
"""

from uuid import UUID

from pydantic import BaseModel, ConfigDict

from filamentry.core.quantities import Grams, UtcInstant


class _FromPort(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class PlannedSpoolOut(_FromPort):
    channel: int
    spool_id: UUID | None
    spool_label: str | None
    spool_code: str | None
    reserved_g: Grams | None  # null: nothing is held


class PlannedPrintOut(_FromPort):
    """A plate in the accepted plan, on the times that are expected now."""

    planned_run_id: UUID
    plate_id: UUID
    project_id: UUID | None  # null: "Just print it"
    copy_number: int
    try_number: int
    place: int  # 0: it isn't in the accepted plan
    is_next: bool
    starts_at: UtcInstant | None  # null: no clock times
    # "Start it by ... and nothing else moves". Null: unknown, or there is no slack.
    latest_start_at: UtcInstant | None
    is_tentative: bool  # the times say "about"
    has_started: bool
    is_demo: bool
    number: str | None
    name: str | None
    project_name: str | None
    part_names: list[str]
    lines: list[PlannedSpoolOut]


class OpenPrintRefOut(_FromPort):
    attempt_id: UUID
    name: str | None


class ShortSpoolOut(_FromPort):
    spool_id: UUID
    spool_label: str
    spool_code: str | None
    short_g: Grams
    at_least: bool
    plate: PlannedPrintOut


class PartBackOut(_FromPort):
    part_id: UUID
    name: str | None
    pieces: int


class BuildPiecesOut(_FromPort):
    """ "9 of 14 pieces", once the result is saved."""

    project_id: UUID
    project_name: str | None
    pieces_ready: int
    pieces_needed: int
    plates_unknown: int
    # Goes back to "still to print". Null: nobody knows how many pieces came out good.
    back_to_print: list[PartBackOut] | None


class PlanEffectOut(_FromPort):
    """What a result means for the accepted plan, which never changes by itself."""

    still_fits: bool | None  # null: it can't be told
    # False: no accepted plan has this print, so nothing is said about one. Only its project is.
    has_plan: bool
    short: list[ShortSpoolOut]
    without_filament: list[PlannedPrintOut]
    # "... but Test clip isn't confirmed yet."
    not_sure_because_of: list[OpenPrintRefOut]
    at_most: list[str]  # spools that may hold less
    waste_missing: bool  # never a plain "still fits"
    waiting_for_fit: list[PlannedPrintOut]
    pieces: BuildPiecesOut | None  # null: no plate of a project


class FiguresLineOut(_FromPort):
    planned_run_id: UUID
    channel: int
    spool_id: UUID
    spool_label: str
    spool_code: str | None
    reserved_g: Grams
    needed_g: Grams | None
    more_g: Grams | None  # 0: still enough
    room_g: Grams | None


class FiguresEffectOut(_FromPort):
    """The row "Your plan" beside new figures of a plate."""

    plate: PlannedPrintOut
    can_be_planned: bool  # false: "Can't be used for a new plan yet"
    still_fits: bool | None
    waste_missing: bool
    lines: list[FiguresLineOut]


class SpoolPlanOut(_FromPort):
    """What the accepted plan still wants of one spool."""

    spool_id: UUID
    needs_g: Grams
    still_fits: bool | None  # null: no sentence says that the plan still fits
    short_g: Grams | None
    at_least: bool
    waste_missing: bool
    used_by: OpenPrintRefOut | None
    plates: list[PlannedPrintOut]


class PlanThenOut(_FromPort):
    """An accepted plan, for the link to its version."""

    plan_id: UUID
    number: int
    accepted_at: UtcInstant
    plates: int
    reserved_g: Grams
    is_accepted_now: bool
    is_demo: bool


class PlansOfPrintOut(_FromPort):
    at_start: PlanThenOut | None  # null: no plan was accepted then
    accepted_during: PlanThenOut | None
