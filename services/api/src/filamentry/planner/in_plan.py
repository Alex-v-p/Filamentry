"""What the planner knows about a model, a revision or a planned print, for other pages.

Everything is worked out at the moment it is asked, with the forecast and the filament of
``follow``. It only reads and takes no lock.
"""

from collections import defaultdict
from collections.abc import Collection, Iterable
from datetime import datetime, timedelta
from decimal import Decimal
from functools import cached_property
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.plan_port import PlannedPrint, PlannedSpool
from filamentry.library import service as library
from filamentry.planner.builds.progress import standings_of
from filamentry.planner.builds.stored import FINISHED, OPEN
from filamentry.planner.contracts import (
    PieceFacts,
    PlanFacts,
    PlannedPlate,
    PrintRef,
    SpoolRef,
    UsedByPrint,
)
from filamentry.planner.follow.facts import PlanNow, read_plan_now
from filamentry.planner.follow.filament import PlanFilament, spools_of
from filamentry.planner.follow.forecast import forecast_of
from filamentry.planner.follow.names import Names
from filamentry.planner.follow.risk import next_run
from filamentry.planner.material_check import HeldPlate
from filamentry.planner.models import ProjectRow
from filamentry.planner.plan_contracts import (
    BuildProgress,
    ExtraWanted,
    Forecast,
    ForecastRun,
    PlanLine,
    PlanRun,
)
from filamentry.planner.schemas_plan import PlateView
from filamentry.spools.free_filament_types import HeldAs

_ZERO = Decimal(0)


class PlanReading:
    """The accepted plan, read once for one question."""

    def __init__(self, now: PlanNow) -> None:
        self.now = now
        self.names = Names(now)
        self.filament = PlanFilament(now)

    @cached_property
    def forecast(self) -> Forecast:
        return forecast_of(self.now)

    @cached_property
    def _times(self) -> dict[UUID, ForecastRun]:
        return {one.run_id: one for one in self.forecast.runs}

    @cached_property
    def next_id(self) -> UUID | None:
        """The plate that is the next to start. A sample plan beside another source has none."""
        found = next_run(self.now, self.forecast) if self.now.is_followed else None

        return None if found is None else found.run_id

    @cached_property
    def waiting(self) -> tuple[PlanRun, ...]:
        """In the order in which they print, without a print yet."""
        to_print = {run.run_id: run for run in self.now.to_print}

        return tuple(to_print[one.run_id] for one in self.forecast.runs if one.run_id in to_print)

    def planned_print(self, run: PlanRun) -> PlannedPrint:
        view: PlateView = self.names.plate(run.run_id)
        times = self._times.get(run.run_id)
        is_next = run.run_id == self.next_id

        return PlannedPrint(
            planned_run_id=run.run_id,
            plate_id=run.plate_id,
            project_id=run.project_id,
            copy_number=run.copy_number,
            try_number=run.try_number,
            place=(run.place or 0) if times is None else times.place,
            is_next=is_next,
            starts_at=None if times is None else times.starts_at,
            latest_start_at=self._latest_start() if is_next else None,
            is_tentative=times is not None and times.starts_tentative,
            has_started=run.run_id in self.now.attempts,
            is_demo=run.is_demo,
            number=view.number,
            name=view.name,
            project_name=view.project_name,
            part_names=tuple(view.part_names),
            lines=tuple(self._planned_spool(run, line) for line in run.lines),
        )

    def _latest_start(self) -> datetime | None:
        """The latest arrival, and then the swap."""
        arrival = self.forecast.latest_arrival_at
        swap_time = timedelta(seconds=self.now.plan.made_with.settings.swap_time_s)

        return None if arrival is None else arrival + swap_time

    def _planned_spool(self, run: PlanRun, line: PlanLine) -> PlannedSpool:
        spool = None if line.spool_id is None else self.names.spool(line.spool_id)

        return PlannedSpool(
            channel=line.channel,
            spool_id=line.spool_id,
            spool_label=None if spool is None else spool.label,
            spool_code=None if spool is None else spool.code,
            reserved_g=self.filament.held_g(run.run_id, line),
        )

    # --- Models ---

    def model_of(self, run: PlanRun) -> UUID | None:
        """None: the plate is gone, and with it the model."""
        plate = self.now.plates.get(run.plate_id)

        if plate is not None:
            return plate.model_id

        project = None if run.project_id is None else self.now.projects.get(run.project_id)

        return None if project is None else project.model_id

    def reserved_g(self, run: PlanRun) -> Decimal | None:
        """Of all its colours together. None: nothing is held for one of them."""
        held = [self.filament.held_g(run.run_id, line) for line in run.lines]
        known = [grams for grams in held if grams is not None]

        return sum(known, _ZERO) if known and len(known) == len(held) else None


# --- Per model ------------------------------------------------------------------------------------


def plan_facts(session: Session, model_ids: Collection[UUID]) -> dict[UUID, PlanFacts]:
    """The models with a plate in the accepted plan that hasn't started. The others are left out:
    what was printed can't be taken out of the plan any more, and what prints now is up to
    ``printer``."""
    now = read_plan_now(session)

    if now is None or not model_ids:
        return {}

    reading = PlanReading(now)
    runs: defaultdict[UUID, list[PlanRun]] = defaultdict(list)

    for run in reading.waiting:
        model_id = reading.model_of(run)

        if model_id is not None and model_id in model_ids:
            runs[model_id].append(run)

    started = {reading.model_of(one.run) for one in now.started}

    return {
        model_id: _facts_of(reading, of_model, has_started=model_id in started)
        for model_id, of_model in runs.items()
    }


def _facts_of(reading: PlanReading, runs: list[PlanRun], *, has_started: bool) -> PlanFacts:
    plates = [_planned_plate(reading, run) for run in runs]

    return PlanFacts(
        next_start_at=plates[0].starts_at,
        has_started=has_started,
        is_tentative=plates[0].is_tentative,
        is_demo=all(run.is_demo for run in runs),
        plates=tuple(plates),
        spools_in_use=_used_by_others(reading, runs),
    )


def _planned_plate(reading: PlanReading, run: PlanRun) -> PlannedPlate:
    planned = reading.planned_print(run)

    return PlannedPlate(
        planned_run_id=run.run_id,
        plate_id=run.plate_id,
        starts_at=planned.starts_at,
        is_tentative=planned.is_tentative,
        reserved_g=reading.reserved_g(run),
    )


def _used_by_others(reading: PlanReading, runs: Iterable[PlanRun]) -> tuple[UsedByPrint, ...]:
    """The prints outside the plan that keep a spool of these plates whole, each with its spools
    in the order of the plan: "The label is using Black A and White"."""
    if not reading.now.is_followed:
        return ()

    spool_ids = list(
        dict.fromkeys(
            line.spool_id for run in runs for line in run.lines if line.spool_id is not None
        )
    )
    found = []

    for one in reading.filament.outside_prints():
        used = [
            spool_id
            for spool_id in spool_ids
            if spool_id in spools_of(one) and _is_held_whole(reading, spool_id, one.attempt_id)
        ]

        if used:
            found.append(
                UsedByPrint(
                    print=PrintRef(one.attempt_id, one.print.name, one.print.end),
                    spools=tuple(_spool_ref(reading, spool_id) for spool_id in used),
                    is_confirmed=one.print.usage_confirmed,
                )
            )

    return tuple(found)


def _is_held_whole(reading: PlanReading, spool_id: UUID, attempt_id: UUID) -> bool:
    """False as well once the spool was weighed after the print, or its grams there are known."""
    return any(
        hold.held_as is HeldAs.WHOLE_SPOOL and hold.print_id == attempt_id
        for hold in reading.filament.free[spool_id].holds
    )


def _spool_ref(reading: PlanReading, spool_id: UUID) -> SpoolRef:
    spool = reading.names.spool(spool_id)

    return SpoolRef(spool.spool_id, spool.label, spool.code)


def planned_revisions(session: Session, revision_ids: Collection[UUID]) -> set[UUID]:
    """Those on a plate of the accepted plan that hasn't started."""
    now = read_plan_now(session)

    if now is None or not revision_ids:
        return set()

    on_plates = {
        content.revision_id
        for run in now.to_print
        if run.plate_id in now.plates
        for content in now.plates[run.plate_id].contents
    }

    return on_plates.intersection(revision_ids)


# --- What a model holds itself --------------------------------------------------------------------


def own_reservations(
    session: Session, extra: Collection[ExtraWanted]
) -> dict[UUID, tuple[HeldPlate, ...]]:
    """By model, for "what the plan reserved for this same model counts as free for it" (D1). A
    print of the plan keeps its reservation until it is confirmed, so those count too.

    A plate on a spool that falls short isn't in it: nobody can say that this one still fits.
    ``extra`` is what planned prints need beyond their reservation. In the order of the plan each
    print gets that as long as there is room; for the others it is too little.
    """
    now = read_plan_now(session)

    if now is None:
        return {}

    reading = PlanReading(now)
    found: defaultdict[UUID, list[HeldPlate]] = defaultdict(list)
    too_little = _without_room(reading, extra)

    for run in now.plan.runs:
        model_id = reading.model_of(run)
        grams = _held_everywhere(reading, run)

        if run.place is not None and model_id is not None and grams:
            too_little_for = run.run_id if run.run_id in too_little else None
            found[model_id].append(HeldPlate(run.plate_id, grams, too_little_for))

    return {model_id: tuple(of_model) for model_id, of_model in found.items()}


def _without_room(reading: PlanReading, extra: Collection[ExtraWanted]) -> set[UUID]:
    """The planned prints whose spools can't give what their new figures ask more."""
    wanted: defaultdict[UUID, defaultdict[UUID, Decimal]] = defaultdict(
        lambda: defaultdict(Decimal)
    )

    for one in extra:
        wanted[one.run_id][one.spool_id] += one.extra_g

    room = {
        one.spool_id: reading.filament.free[one.spool_id].new_plates_g or _ZERO for one in extra
    }
    found = set()

    for run in reading.now.plan.runs:
        of_run = wanted[run.run_id]

        if any(grams > room[spool_id] for spool_id, grams in of_run.items()):
            found.add(run.run_id)
            continue

        for spool_id, grams in of_run.items():
            room[spool_id] -= grams

    return found


def _held_everywhere(reading: PlanReading, run: PlanRun) -> tuple[tuple[UUID, Decimal], ...]:
    """Empty: a colour has nothing reserved, or its spool falls short."""
    grams = []

    for line in run.lines:
        held_g = reading.filament.held_g(run.run_id, line)

        if line.spool_id is None or held_g is None:
            return ()

        if reading.filament.free[line.spool_id].short_g:
            return ()

        grams.append((line.spool_id, held_g))

    return tuple(grams)


# --- Pieces ---------------------------------------------------------------------------------------


def piece_facts(session: Session, model_ids: Collection[UUID]) -> dict[UUID, PieceFacts]:
    """The models with several parts of which a build is open or finished. The newest open one
    counts, else the one that was finished last. A stopped build says nothing."""
    builds: defaultdict[UUID, list[ProjectRow]] = defaultdict(list)

    for project in session.scalars(
        select(ProjectRow)
        .where(ProjectRow.model_id.in_(model_ids), ProjectRow.state.in_((OPEN, FINISHED)))
        .order_by(ProjectRow.created_at, ProjectRow.id)
    ):
        builds[project.model_id].append(project)

    if not builds:
        return {}

    parts = library.parts_of_models(session, sorted(builds))
    shown = {
        model_id: _shown_build(of_model)
        for model_id, of_model in builds.items()
        if len(parts.get(model_id, ())) > 1
    }
    standings = standings_of(session, list(shown.values()))

    return {
        model_id: _pieces_of(standings[build.id].progress(), builds[model_id])
        for model_id, build in shown.items()
    }


def _shown_build(builds: list[ProjectRow]) -> ProjectRow:
    """``builds``: the oldest first."""
    opened = [one for one in builds if one.state == OPEN]

    if opened:
        return opened[-1]

    return max(builds, key=lambda one: (one.finished_at or one.created_at, one.id))


def _pieces_of(standing: BuildProgress, builds: list[ProjectRow]) -> PieceFacts:
    return PieceFacts(
        project_id=standing.project_id,
        is_finished=not any(one.state == OPEN for one in builds),
        pieces_ready=standing.pieces_ready,
        pieces_needed=standing.pieces_needed,
        plates_unknown=standing.plates_unknown,
        times_built=sum(one.sets for one in builds if one.state == FINISHED),
    )
