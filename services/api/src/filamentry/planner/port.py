"""The planner behind ``core/plan_port.py``, for ``printer``, ``imports`` and ``filament``.

It reads the accepted plan and its forecast, takes no lock, and never calculates a plan. Whoever
asks can hold the locks of prints and spools. Every rule here is one of ``follow``, ``builds`` or
``spools``.
"""

from collections.abc import Collection, Mapping
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.plan_port import (
    BuildPieces,
    FiguresEffect,
    FiguresLine,
    OpenPrintRef,
    PartBack,
    PlanEffect,
    PlannedPrint,
    PlansOfPrint,
    PlanThen,
    ResultMeant,
    ShortSpool,
    SpoolPlan,
)
from filamentry.core.quantities import Grams
from filamentry.imports.contracts import EstimateState
from filamentry.planner.accepting.extra_wanted import extra_wanted, in_another_filament
from filamentry.planner.builds.links import Links
from filamentry.planner.builds.progress import ProjectStanding, standing_of
from filamentry.planner.builds.stored import OPEN, model_names
from filamentry.planner.fit_checks import ProjectChecks
from filamentry.planner.follow.facts import read_plan_now
from filamentry.planner.follow.filament import Shortage, spools_of
from filamentry.planner.in_plan import PlanReading
from filamentry.planner.items import read_spool
from filamentry.planner.models import ProjectRow, RunRow
from filamentry.planner.plan_contracts import ExtraWanted, PlanRun, PlanState
from filamentry.planner.plan_models import PlanRow
from filamentry.planner.problem.wishes import current_wishes
from filamentry.planner.schemas_draft import SpoolChange
from filamentry.printer import service as printer

_ZERO = Decimal(0)


class PlannerPort:
    """The ``PlanPort`` of the application. Each question reads the plan once."""

    # --- Planned prints ---

    def next_planned(self, session: Session) -> PlannedPrint | None:
        reading = _read(session)

        if reading is None or reading.next_id is None:
            return None

        run = next(one for one in reading.now.plan.runs if one.run_id == reading.next_id)

        return reading.planned_print(run)

    def planned_plates(
        self, session: Session, plate_ids: Collection[UUID]
    ) -> dict[UUID, tuple[PlannedPrint, ...]]:
        reading = _read(session) if plate_ids else None

        if reading is None:
            return {}

        found: dict[UUID, tuple[PlannedPrint, ...]] = {}

        for run in reading.waiting:
            if run.plate_id in plate_ids:
                found[run.plate_id] = (*found.get(run.plate_id, ()), reading.planned_print(run))

        return found

    def plate_for_run(self, session: Session, run_id: UUID) -> UUID | None:
        return session.scalar(select(RunRow.plate_id).where(RunRow.id == run_id))

    def chosen_spools(self, session: Session, run_id: UUID) -> dict[int, UUID]:
        row = session.get(RunRow, run_id)
        if row is None:
            return {}
        chosen = {item.channel: item.spool_id for item in map(read_spool, row.chosen_spools)}
        for change in current_wishes(session, None).of_kind(SpoolChange):
            if change.run_id == run_id:
                if change.spool_id is None:
                    chosen.pop(change.channel, None)
                else:
                    chosen[change.channel] = change.spool_id
        return chosen

    def planned_runs(self, session: Session, run_ids: Collection[UUID]) -> dict[UUID, PlannedPrint]:
        reading = _read(session) if run_ids else None

        if reading is None:
            return {}

        return {
            run.run_id: reading.planned_print(run)
            for run in reading.now.plan.runs
            if run.run_id in run_ids and run.place is not None
        }

    def projects_of_prints(
        self, session: Session, attempt_ids: Collection[UUID]
    ) -> dict[UUID, UUID]:
        runs = printer.planned_runs_of_prints(session, attempt_ids)

        if not runs:
            return {}

        projects = {
            run_id: project_id
            for run_id, project_id in session.execute(
                select(RunRow.id, RunRow.project_id).where(RunRow.id.in_(set(runs.values())))
            )
            if project_id is not None
        }

        return {
            attempt_id: projects[run_id]
            for attempt_id, run_id in runs.items()
            if run_id in projects
        }

    # --- The result of a print ---

    def effect_of_result(self, session: Session, result: ResultMeant) -> PlanEffect | None:
        reading = _read(session)
        run_id = result.planned_run_id
        planned = {} if reading is None else {run.run_id: run for run in reading.now.plan.runs}

        if reading is not None and not reading.now.is_followed:
            # A sample plan beside another source asks nothing.
            if run_id in planned:
                return None

            reading = None

        waiting_for_fit = () if run_id is None else _waiting_for_fit(session, reading, run_id)
        pieces = None if run_id is None else _pieces_after(session, run_id, result)

        if reading is None or (
            run_id not in planned and not _waiting_spools(reading).keys() & result.used_g.keys()
        ):
            if pieces is None:
                return None

            return PlanEffect(
                still_fits=None, has_plan=False, waiting_for_fit=waiting_for_fit, pieces=pieces
            )

        short = _short_spools(reading)
        without_filament = tuple(
            dict.fromkeys(one.run_id for one, _ in reading.filament.without_filament())
        )
        spool_ids = _waiting_spools(reading)
        free = {spool_id: reading.filament.free[spool_id] for spool_id in spool_ids}
        can_tell = all(one.net_g is not None for one in free.values())

        return PlanEffect(
            still_fits=False if short or without_filament else True if can_tell else None,
            short=short,
            without_filament=tuple(
                reading.planned_print(planned[run_id]) for run_id in without_filament
            ),
            not_sure_because_of=tuple(
                OpenPrintRef(one.attempt_id, one.print.name)
                for one in reading.filament.outside_prints()
                if one.attempt_id != result.attempt_id
                and not one.print.usage_confirmed
                and spools_of(one) & spool_ids.keys()
            ),
            at_most=tuple(
                reading.names.spool(spool_id).label
                for spool_id, one in free.items()
                if one.is_upper_bound
            ),
            waste_missing=any(
                one.reserved_misses_waste or one.prints_miss_waste for one in free.values()
            ),
            waiting_for_fit=waiting_for_fit,
            pieces=pieces,
        )

    def waiting_for_fit(self, session: Session, run_id: UUID) -> tuple[PlannedPrint, ...]:
        return _waiting_for_fit(session, _read(session), run_id)

    # --- The figures of a plate ---

    def effects_of_figures(
        self, session: Session, plate_ids: Collection[UUID]
    ) -> dict[UUID, FiguresEffect]:
        reading = _read(session) if plate_ids else None

        # A sample plan beside another source: a print of its plates is the owner's own.
        if reading is None or not reading.now.is_followed:
            return {}

        found = {}
        extra = extra_wanted(session)
        approved = in_another_filament(session)

        for plate_id in plate_ids:
            plate = reading.now.plates.get(plate_id)
            runs = [run for run in reading.waiting if run.plate_id == plate_id]

            if plate is None or not runs:
                continue

            is_current = plate.state is not None and plate.state.state is EstimateState.CURRENT
            found[plate_id] = _effect_of_figures(
                reading,
                runs,
                {one.channel: one.grams for one in plate.channels},
                extra=extra,
                approved=approved,
                can_be_planned=is_current,
                waste_missing=plate.colour_change_waste is not None,
            )

        return found

    # --- Spools ---

    def on_spools(self, session: Session, spool_ids: Collection[UUID]) -> dict[UUID, SpoolPlan]:
        reading = _read(session) if spool_ids else None

        if reading is None:
            return {}

        short = {one.spool_id: one for one in reading.filament.shortages()}

        return {
            spool_id: _spool_plan(reading, spool_id, runs, short.get(spool_id))
            for spool_id, runs in _waiting_spools(reading).items()
            if spool_id in spool_ids
        }

    # --- Earlier plans ---

    def plans_of_print(
        self,
        session: Session,
        *,
        started_at: datetime | None,
        ended_at: datetime | None,
        recorded_at: datetime,
        is_demo: bool,
    ) -> PlansOfPrint:
        rows = session.scalars(
            select(PlanRow).where(PlanRow.number.is_not(None)).order_by(PlanRow.accepted_at)
        ).all()

        def start_for(row: PlanRow) -> datetime | None:
            """Plans are accepted on the clock of the app, except the one that came with the
            sample data. A sample print has the clock of the recording."""
            is_on_recording = row.is_demo and row.before_accepting is None

            return recorded_at if is_demo and not is_on_recording else started_at

        at_start = [
            row
            for row in rows
            if (start := start_for(row)) is not None and _was_accepted_at(row, start)
        ]
        # The end of a sample print says nothing on the clock of the app.
        during = [
            row
            for row in rows
            if not is_demo
            and row.state != PlanState.UNDONE
            and started_at is not None
            and row.accepted_at is not None
            and started_at < row.accepted_at
            and (ended_at is None or row.accepted_at < ended_at)
        ]

        return PlansOfPrint(
            at_start=_plan_then(at_start[-1]) if at_start else None,
            accepted_during=_plan_then(during[-1]) if during else None,
        )


def _read(session: Session) -> PlanReading | None:
    now = read_plan_now(session)

    return None if now is None else PlanReading(now)


# --- Filament -------------------------------------------------------------------------------------


def _waiting_spools(reading: PlanReading) -> dict[UUID, list[PlanRun]]:
    """The plates that still have to start and hold something, by spool."""
    found: dict[UUID, list[PlanRun]] = {}

    for run in reading.waiting:
        for line in run.lines:
            if line.spool_id is None or reading.filament.held_g(run.run_id, line) is None:
                continue

            of_spool = found.setdefault(line.spool_id, [])

            if run not in of_spool:
                of_spool.append(run)

    return found


def _short_spools(reading: PlanReading) -> tuple[ShortSpool, ...]:
    runs = {run.run_id: run for run in reading.now.plan.runs}
    found = []

    for one in reading.filament.shortages():
        spool = reading.names.spool(one.spool_id)
        found.append(
            ShortSpool(
                spool_id=one.spool_id,
                spool_label=spool.label,
                spool_code=spool.code,
                short_g=one.short_g,
                at_least=one.at_least,
                plate=reading.planned_print(runs[one.run_ids[0]]),
            )
        )

    return tuple(found)


def _spool_plan(
    reading: PlanReading, spool_id: UUID, runs: list[PlanRun], short: Shortage | None
) -> SpoolPlan:
    free = reading.filament.free[spool_id]
    used_by = reading.filament.used_by(spool_id)
    held = [
        reading.filament.held_g(run.run_id, line)
        for run in runs
        for line in run.lines
        if line.spool_id == spool_id
    ]
    # Weighed while a plate of the plan prints from it: no sentence says that the plan still fits.
    can_tell = free.net_g is not None and free.free_unknown_until is None

    return SpoolPlan(
        spool_id=spool_id,
        needs_g=sum((grams for grams in held if grams is not None), _ZERO),
        still_fits=False if short is not None else True if can_tell else None,
        short_g=None if short is None else short.short_g,
        at_least=short is not None and short.at_least,
        waste_missing=free.reserved_misses_waste,
        used_by=None if used_by is None else OpenPrintRef(used_by.attempt_id, used_by.print.name),
        plates=tuple(reading.planned_print(run) for run in runs),
    )


def _effect_of_figures(
    reading: PlanReading,
    runs: list[PlanRun],
    grams: Mapping[int, Grams | None],
    *,
    extra: Collection[ExtraWanted],
    approved: Collection[UUID],
    can_be_planned: bool,
    waste_missing: bool,
) -> FiguresEffect:
    """``extra``: what every planned print needs beyond its reservation. ``approved``: prints in
    another filament, which have their own figures beside these."""
    lines: list[FiguresLine] = []

    if can_be_planned:
        run_ids = {run.run_id for run in runs}
        of_others = [one for one in extra if one.run_id not in run_ids]
        more = {
            (one.run_id, one.channel, one.spool_id): one.extra_g
            for one in extra
            if one.run_id in run_ids
        }
        lines = [
            line
            for run in runs
            if run.run_id not in approved
            for line in _lines(reading, run, grams, more, of_others)
        ]

    return FiguresEffect(
        plate=reading.planned_print(runs[0]),
        can_be_planned=can_be_planned,
        still_fits=_has_room(lines) if lines and not waste_missing else None,
        waste_missing=waste_missing,
        lines=tuple(lines),
    )


def _lines(
    reading: PlanReading,
    run: PlanRun,
    grams: Mapping[int, Grams | None],
    more: Mapping[tuple[UUID, int, UUID], Decimal],
    of_others: Collection[ExtraWanted],
) -> list[FiguresLine]:
    found = []

    for line in run.lines:
        held_g = reading.filament.held_g(run.run_id, line)

        # Without a reservation there is nothing to compare with.
        if line.spool_id is None or held_g is None:
            continue

        spool = reading.names.spool(line.spool_id)
        needed_g = reading.filament.needed_g(grams.get(line.channel))
        found.append(
            FiguresLine(
                planned_run_id=run.run_id,
                channel=line.channel,
                spool_id=line.spool_id,
                spool_label=spool.label,
                spool_code=spool.code,
                reserved_g=held_g,
                needed_g=needed_g,
                more_g=(
                    None
                    if needed_g is None
                    else more.get((run.run_id, line.channel, line.spool_id), _ZERO)
                ),
                room_g=_room_beside(reading, line.spool_id, of_others),
            )
        )

    return found


def _room_beside(
    reading: PlanReading, spool_id: UUID, of_others: Collection[ExtraWanted]
) -> Decimal | None:
    """What new plates can get, without what other planned prints ask more (criterion 59)."""
    free_g = reading.filament.free[spool_id].new_plates_g
    wanted_g = sum((one.extra_g for one in of_others if one.spool_id == spool_id), _ZERO)

    return None if free_g is None else max(free_g - wanted_g, _ZERO)


def _has_room(lines: list[FiguresLine]) -> bool | None:
    """Whether every spool still has what the prints on it need beyond their reservation."""
    more: dict[UUID, Decimal] = {}

    for line in lines:
        if line.more_g is None:
            return None

        more[line.spool_id] = more.get(line.spool_id, _ZERO) + line.more_g

    room = {line.spool_id: line.room_g for line in lines}
    answers = [
        True if grams == 0 else None if (left := room[spool_id]) is None else grams <= left
        for spool_id, grams in more.items()
    ]

    if False in answers:
        return False

    return None if None in answers else True


# --- Projects -------------------------------------------------------------------------------------


def _waiting_for_fit(
    session: Session, reading: PlanReading | None, run_id: UUID
) -> tuple[PlannedPrint, ...]:
    """Empty as well when an earlier print of this test fits already."""
    run = (
        None
        if reading is None
        else next((one for one in reading.now.plan.runs if one.run_id == run_id), None)
    )

    if reading is None or run is None:
        return _waiting_outside_the_plan(session, reading, run_id)

    if run.project_id is None:
        return ()

    plate_ids = Links.read(session, run.project_id).waiting_for(run.plate_id)

    return tuple(
        reading.planned_print(one)
        for one in reading.waiting
        if one.project_id == run.project_id
        and one.plate_id in plate_ids
        and reading.now.fit_check_before(one) is not None
    )


def _waiting_outside_the_plan(
    session: Session, reading: PlanReading | None, run_id: UUID
) -> tuple[PlannedPrint, ...]:
    """The plan was removed, or replaced, while this test printed. The plates of its project still
    wait for it. One that is in the plan of now has its times."""
    row = session.get(RunRow, run_id)
    project = (
        None
        if row is None or row.project_id is None
        else session.get(ProjectRow, row.project_id, populate_existing=True)
    )

    if row is None or project is None or project.state != OPEN:
        return ()

    checks = ProjectChecks(session, project)

    if row.plate_id not in checks.open_plates():
        return ()

    plate_ids = checks.links.waiting_for(row.plate_id)
    planned = {} if reading is None else {one.run_id: one for one in reading.waiting}

    return tuple(
        reading.planned_print(planned[one.id])
        if reading is not None and one.id in planned
        else _not_planned(checks, one)
        for one in checks.runs
        if one.plate_id in plate_ids
        # Without the plates that were taken out of the project.
        and one.plate_id in checks.names.plates
        and one.id not in checks.attempts
        and not one.is_left_out
    )


def _not_planned(checks: ProjectChecks, run: RunRow) -> PlannedPrint:
    """A print of the planning list that no accepted plan has: no place, no times, no spools."""
    view = checks.names.view(run, checks.runs)

    return PlannedPrint(
        planned_run_id=run.id,
        plate_id=run.plate_id,
        project_id=run.project_id,
        copy_number=run.copy_number,
        try_number=run.try_number,
        place=0,
        is_next=False,
        starts_at=None,
        latest_start_at=None,
        is_tentative=False,
        has_started=False,
        is_demo=run.is_demo,
        number=view.number,
        name=view.name,
        project_name=view.project_name,
        part_names=tuple(view.part_names),
        lines=(),
    )


def _pieces_after(session: Session, run_id: UUID, result: ResultMeant) -> BuildPieces | None:
    row = session.get(RunRow, run_id)
    project = (
        None
        if row is None or row.project_id is None
        else session.get(ProjectRow, row.project_id, populate_existing=True)
    )

    if project is None:
        return None

    standing = standing_of(session, project)
    now = standing.progress()

    return BuildPieces(
        project_id=project.id,
        project_name=model_names(session, [project.model_id]).get(project.model_id),
        pieces_ready=now.pieces_ready,
        pieces_needed=now.pieces_needed,
        plates_unknown=now.plates_unknown,
        back_to_print=(
            None
            if result.good_pieces is None
            else _back_to_print(standing, run_id, result.good_pieces)
        ),
    )


def _back_to_print(
    standing: ProjectStanding, run_id: UUID, good_pieces: Mapping[UUID, int]
) -> tuple[PartBack, ...]:
    """The pieces of this print that aren't good, as far as the project still misses them."""
    attempt = standing.attempts.get(run_id)
    missing = standing.missing()
    lost: dict[UUID, int] = {}

    for content in () if attempt is None else attempt.contents:
        part = standing.part_of(content.revision_id)

        if part is not None:
            not_good = content.copies - good_pieces.get(content.revision_id, 0)
            lost[part.part_id] = lost.get(part.part_id, 0) + not_good

    return tuple(
        PartBack(part_id, standing.names.get(part_id), pieces)
        for part_id, not_good in lost.items()
        if (pieces := min(not_good, missing.get(part_id, 0))) > 0
    )


# --- Versions -------------------------------------------------------------------------------------


def _was_accepted_at(row: PlanRow, moment: datetime) -> bool:
    return (
        row.accepted_at is not None
        and row.accepted_at <= moment
        and (row.closed_at is None or moment < row.closed_at)
    )


def _plan_then(row: PlanRow) -> PlanThen:
    assert row.number is not None and row.accepted_at is not None  # noqa: S101 - it was accepted

    return PlanThen(
        plan_id=row.id,
        number=row.number,
        accepted_at=row.accepted_at,
        plates=row.plates_planned,
        reserved_g=row.reserved_g,
        is_accepted_now=row.state == PlanState.ACCEPTED,
        is_demo=row.is_demo,
    )
