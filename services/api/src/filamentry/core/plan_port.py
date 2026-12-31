"""What a change means for the accepted plan, for modules that may not call the planner.

``printer``, ``imports`` and ``filament`` ask ``plan()``. ``modules.py`` connects the planner when
the application starts; without one every answer is "there is no plan". It only reads: whoever has
to tell the planner something announces it (``core/listeners.py``).

A caller can hold the locks of prints and spools, so no answer may take a lock.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.quantities import Grams


@dataclass(frozen=True)
class PlannedSpool:
    """One colour of a planned print. ``spool_id`` None: nothing is held for it."""

    channel: int
    spool_id: UUID | None
    spool_label: str | None
    spool_code: str | None
    # Held now, with the spare. None: nothing.
    reserved_g: Grams | None


@dataclass(frozen=True)
class PlannedPrint:
    """A plate in the accepted plan. Its times are the forecast of now, not those of the plan."""

    planned_run_id: UUID
    plate_id: UUID
    project_id: UUID | None  # None: "Just print it"
    copy_number: int
    try_number: int
    place: int  # 0: it isn't in the accepted plan
    # The first one in the order without a print.
    is_next: bool
    # None: no clock times, because the end of the running print is unknown.
    starts_at: datetime | None
    # The latest start that moves nothing else. None: unknown, or there is no slack.
    latest_start_at: datetime | None
    # The times say "about".
    is_tentative: bool
    has_started: bool
    is_demo: bool
    # Names as the planner page shows them. None: the plate or the model is gone.
    number: str | None
    name: str | None
    project_name: str | None
    part_names: tuple[str, ...]
    lines: tuple[PlannedSpool, ...]


@dataclass(frozen=True)
class ResultMeant:
    """The result of a print as it stands in the form. Ask while that is tried out: everything
    else is read as the save would leave it."""

    attempt_id: UUID | None  # None: a print that is being logged
    planned_run_id: UUID | None
    # Per revision how many pieces are good. None: nobody knows what was on the plate.
    good_pieces: Mapping[UUID, int] | None
    # Per spool what the print took. None: "Don't know yet".
    used_g: Mapping[UUID, Grams | None]


@dataclass(frozen=True)
class ShortSpool:
    spool_id: UUID
    spool_label: str
    spool_code: str | None
    short_g: Grams
    # A print outside the plan uses it too, so more can be missing.
    at_least: bool
    # The first planned print that falls short.
    plate: PlannedPrint


@dataclass(frozen=True)
class PartBack:
    """Pieces of one part that go back to "still to print"."""

    part_id: UUID
    name: str | None
    pieces: int


@dataclass(frozen=True)
class BuildPieces:
    """The project of a print, once its result is saved."""

    project_id: UUID
    project_name: str | None
    pieces_ready: int
    pieces_needed: int
    # Prints whose contents nobody knows. Their pieces are never counted as 0.
    plates_unknown: int
    # None: nobody knows how many pieces came out good.
    back_to_print: tuple[PartBack, ...] | None


@dataclass(frozen=True)
class OpenPrintRef:
    attempt_id: UUID
    name: str | None


@dataclass(frozen=True)
class PlanEffect:
    # None: it can't be told, for example because grams are unknown.
    still_fits: bool | None
    # False: no accepted plan has this print or its spools. Then only ``waiting_for_fit`` and
    # ``pieces`` say something, from the project of the planned print.
    has_plan: bool = True
    short: tuple[ShortSpool, ...] = ()
    # Plates whose filament was given back and doesn't fit any more.
    without_filament: tuple[PlannedPrint, ...] = ()
    # Prints whose filament isn't known yet, so "still fits" isn't sure.
    not_sure_because_of: tuple[OpenPrintRef, ...] = ()
    # Spools of the plan that show "At most": they may hold less. By name.
    at_most: tuple[str, ...] = ()
    # Colour-change waste isn't in the grams, so "still fits" is never plain.
    waste_missing: bool = False
    # Planned prints that wait for the fit of this one.
    waiting_for_fit: tuple[PlannedPrint, ...] = ()
    # None: the print is no plate of a project.
    pieces: BuildPieces | None = None


@dataclass(frozen=True)
class FiguresLine:
    """One colour of a planned print against the figures of its plate."""

    planned_run_id: UUID
    channel: int
    spool_id: UUID
    spool_label: str
    spool_code: str | None
    reserved_g: Grams
    # With the spare that the plan was made with. None: the grams are unknown.
    needed_g: Grams | None
    # What it needs beyond the reservation. 0: still enough. None: unknown.
    more_g: Grams | None
    # What new plates can still get from that spool. None: unknown.
    room_g: Grams | None


@dataclass(frozen=True)
class FiguresEffect:
    """What figures of a plate mean for its prints in the accepted plan, which never changes."""

    plate: PlannedPrint
    # False: these figures are old or not confirmed, so there is nothing to compare.
    can_be_planned: bool
    # Everything it needs more still has room. None: it can't be told.
    still_fits: bool | None
    waste_missing: bool
    lines: tuple[FiguresLine, ...]


@dataclass(frozen=True)
class SpoolPlan:
    """What the accepted plan still wants of one spool."""

    spool_id: UUID
    # Reserved for plates that haven't started.
    needs_g: Grams
    # None: it can't be told, for example until a print ends. Then no sentence says that it fits.
    still_fits: bool | None
    short_g: Grams | None
    at_least: bool
    waste_missing: bool
    # A print outside the plan that uses this spool, or did and isn't confirmed.
    used_by: OpenPrintRef | None
    # In the order of the plan.
    plates: tuple[PlannedPrint, ...]


@dataclass(frozen=True)
class PlanThen:
    """The plan that was accepted at some moment, for the link to its version."""

    plan_id: UUID
    number: int
    accepted_at: datetime
    plates: int
    reserved_g: Grams
    is_accepted_now: bool
    is_demo: bool


@dataclass(frozen=True)
class PlansOfPrint:
    """``at_start`` None: no plan was accepted then. ``accepted_during``: the last one that was
    accepted while it printed."""

    at_start: PlanThen | None
    accepted_during: PlanThen | None


class PlanPort(Protocol):
    def next_planned(self, session: Session) -> PlannedPrint | None:
        """None as well for a sample plan beside another source: that one asks nothing."""
        ...

    def planned_plates(
        self, session: Session, plate_ids: Collection[UUID]
    ) -> dict[UUID, tuple[PlannedPrint, ...]]:
        """The prints of these plates that the accepted plan still has to start. A plate without
        any is left out."""
        ...

    def plate_for_run(self, session: Session, run_id: UUID) -> UUID | None:
        """Include unscheduled copies so a draft and a recorded action use the same plate."""
        ...

    def chosen_spools(self, session: Session, run_id: UUID) -> dict[int, UUID]: ...

    def planned_runs(self, session: Session, run_ids: Collection[UUID]) -> dict[UUID, PlannedPrint]:
        """Those with a place in the accepted plan, started ones too."""
        ...

    def projects_of_prints(
        self, session: Session, attempt_ids: Collection[UUID]
    ) -> dict[UUID, UUID]:
        """Which build each print was made for, including older plans."""
        ...

    def effect_of_result(self, session: Session, result: ResultMeant) -> PlanEffect | None:
        """None: this print is no plate of a project, and neither it nor its spools are in the
        accepted plan."""
        ...

    def waiting_for_fit(self, session: Session, run_id: UUID) -> tuple[PlannedPrint, ...]:
        """The plates that wait until the owner says whether this print fits, also without an
        accepted plan."""
        ...

    def effects_of_figures(
        self, session: Session, plate_ids: Collection[UUID]
    ) -> dict[UUID, FiguresEffect]:
        """What the figures that these plates have now mean, for new ones asked while they are
        tried out. Without plates that the accepted plan doesn't still have to start."""
        ...

    def on_spools(self, session: Session, spool_ids: Collection[UUID]) -> dict[UUID, SpoolPlan]:
        """Without the spools of which the accepted plan wants nothing more."""
        ...

    def plans_of_print(
        self,
        session: Session,
        *,
        started_at: datetime | None,
        ended_at: datetime | None,
        recorded_at: datetime,
        is_demo: bool,
    ) -> PlansOfPrint:
        """``recorded_at``: when the app first knew of it, on the real clock."""
        ...


class NoPlan:
    """The answers without a planner, or without an accepted plan."""

    def next_planned(self, session: Session) -> PlannedPrint | None:
        return None

    def planned_plates(
        self, session: Session, plate_ids: Collection[UUID]
    ) -> dict[UUID, tuple[PlannedPrint, ...]]:
        return {}

    def plate_for_run(self, session: Session, run_id: UUID) -> UUID | None:
        return None

    def chosen_spools(self, session: Session, run_id: UUID) -> dict[int, UUID]:
        return {}

    def planned_runs(self, session: Session, run_ids: Collection[UUID]) -> dict[UUID, PlannedPrint]:
        return {}

    def projects_of_prints(
        self, session: Session, attempt_ids: Collection[UUID]
    ) -> dict[UUID, UUID]:
        return {}

    def effect_of_result(self, session: Session, result: ResultMeant) -> PlanEffect | None:
        return None

    def waiting_for_fit(self, session: Session, run_id: UUID) -> tuple[PlannedPrint, ...]:
        return ()

    def effects_of_figures(
        self, session: Session, plate_ids: Collection[UUID]
    ) -> dict[UUID, FiguresEffect]:
        return {}

    def on_spools(self, session: Session, spool_ids: Collection[UUID]) -> dict[UUID, SpoolPlan]:
        return {}

    def plans_of_print(
        self,
        session: Session,
        *,
        started_at: datetime | None,
        ended_at: datetime | None,
        recorded_at: datetime,
        is_demo: bool,
    ) -> PlansOfPrint:
        return PlansOfPrint(at_start=None, accepted_during=None)


_connected: PlanPort = NoPlan()


def connect(port: PlanPort) -> None:
    """Called once, when the modules are loaded."""
    global _connected
    _connected = port


def plan() -> PlanPort:
    return _connected
