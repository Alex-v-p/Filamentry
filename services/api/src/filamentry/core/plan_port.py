"""What a change means for the accepted plan, for modules that may not call the planner.

``printer`` and ``imports`` ask ``plan()``. ``modules.py`` connects the planner when the
application starts; without one every answer is "there is no plan". It only reads: whoever has to
tell the planner something announces it (``core/listeners.py``).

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
class PlannedPrint:
    """A plate in the accepted plan. Its times are the forecast of now, not those of the plan."""

    planned_run_id: UUID
    plate_id: UUID
    project_id: UUID | None  # None: "Just print it"
    copy_number: int
    try_number: int
    place: int
    # The first one in the order without a print.
    is_next: bool
    # None: no clock times, because the end of the running print is unknown.
    starts_at: datetime | None
    # The latest start that moves nothing else. None: unknown, or there is no slack.
    latest_start_at: datetime | None
    # The times say "about".
    is_tentative: bool


@dataclass(frozen=True)
class ResultMeant:
    """The result of a print as it stands in the form, before it is saved."""

    attempt_id: UUID | None  # None: a print that is being logged
    planned_run_id: UUID | None
    # Per revision how many pieces are good. None: nobody knows what was on the plate.
    good_pieces: Mapping[UUID, int] | None
    # Per spool what the print took. None: "Don't know yet".
    used_g: Mapping[UUID, Grams | None]


@dataclass(frozen=True)
class ShortSpool:
    spool_id: UUID
    short_g: Grams
    # The first planned print that falls short.
    planned_run_id: UUID


@dataclass(frozen=True)
class PlanEffect:
    # None: it can't be told, for example because grams are unknown.
    still_fits: bool | None
    short: tuple[ShortSpool, ...] = ()
    # Prints whose filament isn't known yet, so "still fits" isn't sure.
    not_sure_because_of: tuple[UUID, ...] = ()
    # Planned prints that wait for the fit of this one.
    waiting_for_fit: tuple[UUID, ...] = ()


class PlanPort(Protocol):
    def next_planned(self, session: Session) -> PlannedPrint | None: ...

    def planned_plates(
        self, session: Session, plate_ids: Collection[UUID]
    ) -> dict[UUID, tuple[PlannedPrint, ...]]:
        """The prints of these plates in the accepted plan. A plate that isn't in it is left out."""
        ...

    def planned_runs(
        self, session: Session, run_ids: Collection[UUID]
    ) -> dict[UUID, PlannedPrint]: ...

    def effect_of_result(self, session: Session, result: ResultMeant) -> PlanEffect | None:
        """None: there is no accepted plan."""
        ...

    def effect_of_figures(self, session: Session, plate_id: UUID) -> PlanEffect | None:
        """What the figures that the plate has now mean. None: it isn't in the accepted plan."""
        ...


class NoPlan:
    """The answers without a planner, or without an accepted plan."""

    def next_planned(self, session: Session) -> PlannedPrint | None:
        return None

    def planned_plates(
        self, session: Session, plate_ids: Collection[UUID]
    ) -> dict[UUID, tuple[PlannedPrint, ...]]:
        return {}

    def planned_runs(self, session: Session, run_ids: Collection[UUID]) -> dict[UUID, PlannedPrint]:
        return {}

    def effect_of_result(self, session: Session, result: ResultMeant) -> PlanEffect | None:
        return None

    def effect_of_figures(self, session: Session, plate_id: UUID) -> PlanEffect | None:
        return None


_connected: PlanPort = NoPlan()


def connect(port: PlanPort) -> None:
    """Called once, when the modules are loaded."""
    global _connected
    _connected = port


def plan() -> PlanPort:
    return _connected
