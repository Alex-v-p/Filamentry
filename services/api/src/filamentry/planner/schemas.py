"""Request and response bodies of the planner's routes."""

from dataclasses import asdict
from datetime import date, datetime
from enum import StrEnum
from typing import Any, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from filamentry.activity.contracts import ActorType
from filamentry.core.quantities import Grams, SignedGrams, UtcInstant
from filamentry.planner.contracts import (
    ChosenSpool,
    DateKind,
    DateValues,
    HourLine,
    HoursOwner,
    NewPlanItem,
    PlanItem,
    PlannerDate,
    PlannerSettings,
    PlannerUndo,
    PlannerValues,
    PlateRef,
    ProjectState,
    StoppedProject,
    StopPreview,
)
from filamentry.planner.schemas_plan import PlateView

# A percentage with one decimal travels as a string, like grams.
Percent = SignedGrams


class HourLineBody(BaseModel):
    """Local times as "HH:MM". An end at or before the start is on the next day."""

    model_config = ConfigDict(from_attributes=True)

    start: str
    end: str

    def to_line(self) -> HourLine:
        return HourLine(self.start, self.end)


def _lines(bodies: list[HourLineBody] | None) -> tuple[HourLine, ...] | None:
    return None if bodies is None else tuple(body.to_line() for body in bodies)


class SettingsRequest(BaseModel):
    """The whole record. The two switches of the planner's rules page may be left out."""

    weekday_hours: list[HourLineBody] | None
    weekend_hours: list[HourLineBody] | None
    sleep_hours: HourLineBody
    prints_may_run_overnight: bool
    avoid_night_ends: bool
    fewer_loads: bool | None = None
    avoid_leftovers: bool | None = None
    finish_later_s: int
    swap_time_s: int
    extra_percent: Percent
    extra_g: SignedGrams
    weigh_old_after_days: int
    version: int

    def to_values(self, current: PlannerValues) -> PlannerValues:
        fewer_loads = current.fewer_loads if self.fewer_loads is None else self.fewer_loads
        avoid_leftovers = (
            current.avoid_leftovers if self.avoid_leftovers is None else self.avoid_leftovers
        )

        return PlannerValues(
            weekday_hours=_lines(self.weekday_hours),
            weekend_hours=_lines(self.weekend_hours),
            sleep_hours=self.sleep_hours.to_line(),
            prints_may_run_overnight=self.prints_may_run_overnight,
            avoid_night_ends=self.avoid_night_ends,
            fewer_loads=fewer_loads,
            avoid_leftovers=avoid_leftovers,
            finish_later_s=self.finish_later_s,
            swap_time_s=self.swap_time_s,
            extra_percent=self.extra_percent,
            extra_g=self.extra_g,
            weigh_old_after_days=self.weigh_old_after_days,
        )


class SettingsPlanReason(StrEnum):
    SWAP_HOURS = "swap_hours"  # a swap falls outside your hours
    AWAY = "away"  # a swap falls in days away
    PRINTS_AT_NIGHT = "prints_at_night"  # while prints may not run overnight


class SettingsPlanEffect(BaseModel):
    """The first swap or plate of the accepted plan that the settings don't allow any more."""

    reason: SettingsPlanReason
    plate: PlateView
    swap_at: UtcInstant | None
    starts_at: UtcInstant | None
    ends_at: UtcInstant | None
    is_tentative: bool  # "about"


class SettingsView(BaseModel):
    weekday_hours: list[HourLineBody] | None
    weekend_hours: list[HourLineBody] | None
    sleep_hours: HourLineBody
    prints_may_run_overnight: bool
    avoid_night_ends: bool
    fewer_loads: bool
    avoid_leftovers: bool
    finish_later_s: int
    swap_time_s: int
    extra_percent: Percent
    extra_g: Grams
    weigh_old_after_days: int
    version: int
    hours_owner: HoursOwner | None
    updated_at: datetime | None
    updated_by: ActorType | None
    # Set at installation, only shown.
    timezone: str
    # On the planner's clock: the first day new dates can start.
    today: date
    # Null: there is no accepted plan, or everything in it still fits.
    plan_effect: SettingsPlanEffect | None = None
    # Plates that no plan can have while prints may not run overnight: "No plan is possible for
    # Frame while this is off."
    never_fit: list[PlateRef] = []

    @classmethod
    def of(
        cls,
        settings: PlannerSettings,
        *,
        timezone: str,
        today: date,
        plan_effect: SettingsPlanEffect | None,
        never_fit: list[PlateRef],
    ) -> Self:
        return cls.model_validate(
            {
                **asdict(settings),
                "timezone": timezone,
                "today": today,
                "plan_effect": plan_effect,
                "never_fit": never_fit,
            }
        )


class SettingsSaved(SettingsView):
    event_id: UUID | None  # None: nothing differed, so there is nothing to undo


class DatesRequest(BaseModel):
    kind: DateKind
    first_day: date
    from_time: str
    last_day: date
    until_time: str

    def to_values(self) -> DateValues:
        return DateValues(self.kind, self.first_day, self.from_time, self.last_day, self.until_time)


class DatesChange(DatesRequest):
    version: int


class DatesView(BaseModel):
    id: UUID
    kind: DateKind
    first_day: date
    from_time: str
    last_day: date
    until_time: str
    is_demo: bool
    version: int

    @classmethod
    def of(cls, dates: PlannerDate) -> Self:
        return cls.model_validate(asdict(dates))


class DatesSaved(DatesView):
    event_id: UUID | None  # None: nothing differed


class DatesRemoved(BaseModel):
    event_id: UUID


class UndoView(BaseModel):
    event_id: UUID | None  # None for a preview
    # Values before and after, in the form of an entry's ``changes``.
    changes: dict[str, Any]
    detail: str
    sample_hours_removed: bool
    sample_dates_removed: bool

    @classmethod
    def of(cls, done: PlannerUndo) -> Self:
        return cls.model_validate(asdict(done))


# The fields a stored result of ``run_once`` needs.
class SaveResult(BaseModel):
    event_id: UUID | None


# --- The planning list ----------------------------------------------------------------------------


class ChosenSpoolBody(BaseModel):
    """The spool for one colour of a plate. Without a set number it is for every set."""

    plate_id: UUID
    channel: int = Field(ge=1)
    spool_id: UUID
    set_number: int | None = Field(default=None, ge=1, le=99)
    # The owner's OK for another colour or material than the plate has.
    is_approved: bool = False


class ItemRequest(BaseModel):
    model_id: UUID
    # The revision the page showed. None: the one in use.
    revision_id: UUID | None = None
    plate_ids: list[UUID] = Field(min_length=1, max_length=500)
    sets: int = Field(default=1, ge=1, le=99)
    spools: list[ChosenSpoolBody] = Field(default=[], max_length=2000)

    def to_item(self) -> NewPlanItem:
        return NewPlanItem(
            model_id=self.model_id,
            plate_ids=tuple(self.plate_ids),
            sets=self.sets,
            spools=tuple(ChosenSpool(**dict(one)) for one in self.spools),
            revision_id=self.revision_id,
        )


class ItemAdded(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    project_id: UUID
    run_ids: list[UUID]  # one per plate and set


class ProjectChange(BaseModel):
    version: int  # as the page showed it


class KeptPrintView(BaseModel):
    plate_name: str | None  # else the name of the print. None: it has neither
    is_printing: bool  # else it waits to be confirmed


class StopPreviewView(BaseModel):
    """What stopping a project does. Prints that run or wait to be confirmed are left alone."""

    version: int
    prints_freed: int
    freed_g: Grams
    kept_g: Grams
    kept: list[KeptPrintView]
    has_prints: bool

    @classmethod
    def of(cls, preview: StopPreview) -> Self:
        return cls.model_validate(asdict(preview))


class ProjectStopped(BaseModel):
    version: int  # for opening it again
    freed_g: Grams
    kept_g: Grams
    can_undo: bool  # nothing was reserved or printed

    @classmethod
    def of(cls, stopped: StoppedProject) -> Self:
        done = stopped.done

        return cls(
            version=stopped.version,
            freed_g=done.freed_g,
            kept_g=done.kept_g,
            can_undo=done.can_undo,
        )


class ProjectOpened(BaseModel):
    version: int


class PlateRemoved(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    version: int
    event_id: UUID  # for Undo


class ApprovedFilament(BaseModel):
    material: str | None
    colour_name: str | None


class PlannedSpoolView(BaseModel):
    channel: int
    spool_id: UUID
    # The filament the owner approved in place of the plate's own.
    approved: ApprovedFilament | None


class ListedPrintView(BaseModel):
    run_id: UUID
    copy_number: int
    is_demo: bool
    is_waiting: bool
    spools: list[PlannedSpoolView]


class ListedPlateView(BaseModel):
    plate_id: UUID
    name: str | None
    number: str | None
    prints: list[ListedPrintView]


class ProjectProgressView(BaseModel):
    is_printing: bool
    has_print_to_confirm: bool
    holds_filament: bool  # reserved, or in use by a print that isn't confirmed


class PlanItemView(BaseModel):
    """A project, open or not."""

    project_id: UUID
    version: int
    model_id: UUID
    model_name: str | None
    sets: int
    added_at: UtcInstant
    state: ProjectState
    closed_at: UtcInstant | None  # when it was stopped or finished
    prints_total: int
    prints_waiting: int  # no print of it has started
    plates: list[ListedPlateView]
    progress: ProjectProgressView

    @classmethod
    def of(cls, item: PlanItem) -> Self:
        return cls.model_validate(
            {
                **asdict(item),
                "prints_total": item.prints_total,
                "prints_waiting": item.prints_waiting,
            }
        )
