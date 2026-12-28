"""The accepted plan that comes with the demo data: loading it and taking it away again.

Only the loader of the sample data writes a plan like this, without a calculation and without the
check for spools in use: by the rules nobody could accept it then, because a print outside the plan
has printed from two of its spools since 18:01 (D5, "Sample data beside your own"). Every later
change follows the rules.
"""

from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    APP,
    OWNER,
    SAMPLE_ENTRY,
    ActivityEvent,
    LinkedItem,
    UndoRule,
)
from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.ids import new_id
from filamentry.core.quantities import format_decimal
from filamentry.imports import service as imports
from filamentry.imports.contracts import PlateRequirement
from filamentry.library import service as library
from filamentry.library.contracts import PartKind
from filamentry.planner import plan_store, preferences
from filamentry.planner.accepting import history, holding, plan_rows
from filamentry.planner.accepting.applying import hold_all, move_reservations
from filamentry.planner.builds.answers import begin_project
from filamentry.planner.builds.runs import match_copies
from filamentry.planner.builds.stored import OPEN, STOPPED
from filamentry.planner.builds.wanted import is_test_plate, parts_on
from filamentry.planner.contracts import PlannerValues, SamplePlan
from filamentry.planner.demo_removal import SAMPLE_WEEKDAY_HOURS, SAMPLE_WEEKEND_HOURS
from filamentry.planner.engine.calendar import Calendar, to_instant, to_seconds
from filamentry.planner.engine.reserve import reserve_grams
from filamentry.planner.engine.types import ReservePolicy
from filamentry.planner.first_moment import operator_hours
from filamentry.planner.follow.schedule import Bed, NextPrint, make_schedule
from filamentry.planner.models import ProjectPartRow, ProjectPlateRow, ProjectRow, RunRow
from filamentry.planner.plan_contracts import (
    Cause,
    CauseCode,
    LinkKind,
    NewPlan,
    PlanBasis,
    PlanLine,
    PlanMadeWith,
    PlanRun,
    PlanState,
    PlanTotals,
    StoredPlan,
)
from filamentry.planner.plan_models import PlanRow, PlanRunRow, PlateLinkRow, ReminderRow
from filamentry.planner.removing import take_out_of_plan
from filamentry.printer import service as printer
from filamentry.spools import service as spools

# Always the same, so that the demo is recognised when it is loaded again or removed.
SAMPLE_PROJECT_ID = UUID("00000000-0000-7000-8000-0000000d9011")
# It wasn't calculated from anything, so nothing can be compared with it. Only this plan has it.
_BASIS = "the sample plan"

_ZERO = Decimal(0)
_DAYS = 14


def load_sample_plan(session: Session, sample: SamplePlan) -> bool:
    """Whether it is the accepted plan. With a plan of the owner's own, or with too little on one of
    its spools, it only stands in the earlier versions, not accepted, and reserves nothing.

    Requires that ``remove_sample_plan`` took away an earlier one, which also takes the lock of the
    planner.
    """
    plates = imports.plate_requirements(session, [one.plate_id for one in sample.plates])
    project_id = _add_project(session, sample, plates)
    plan = _plan_of(session, sample, plates, project_id)
    is_accepted = plan_store.accepted_plan(session) is None and _has_enough(session, plan)

    if not is_accepted:
        _store_not_accepted(session, plan, sample.accepted_at)

        return False

    # Every spool counts as unchanged, so only the kind of spool is checked and not what is free.
    unchanged = holding.read_revisions(holding.stored_revisions(session))
    models = history.models_of(session, plan.runs)
    note = move_reservations(
        session,
        OWNER,
        release=(),
        reserve=holding.lines_to_reserve(session, plan.runs),
        models=models,
        unchanged_since=unchanged,
    )
    plan_id = plan_rows.store_and_accept(session, plan, sample.accepted_at)
    what = history.names(models)
    activity.record(
        session,
        ActivityEvent(
            actor=OWNER,
            action=history.ACCEPTED,
            target_type=history.PLAN,
            target_id=plan_id,
            sentence=t"Accepted the plan for {what}",
            detail=note.detail,
            items=(*models, _item_of(session, plan_id), *note.items),
            changes=dict(note.changes),
            facts={
                "plan_id": str(plan_id),
                "reserved_g": format_decimal(plan.totals.reserved_g),
                "replaces": None,
            },
            undo=UndoRule(possible=False, reason=SAMPLE_ENTRY),
            occurred_at=sample.accepted_at,
            sample=True,
        ),
    )

    return True


def _item_of(session: Session, plan_id: UUID) -> LinkedItem:
    plan = plan_store.read_plan(session, plan_id)
    assert plan is not None  # noqa: S101 - it was stored just now

    return history.plan_item(plan)


def _has_enough(session: Session, plan: NewPlan) -> bool:
    """The owner can have used a spool up, or weighed it with less on it, before the demo was loaded
    again."""
    net_g = {one.spool_id: one.net_g for one in spools.list_stock(session)}
    reserved_g: defaultdict[UUID, Decimal] = defaultdict(Decimal)

    for run in plan.runs:
        for line in run.lines:
            if line.spool_id is not None:
                reserved_g[line.spool_id] += line.reserved_g or _ZERO

    return all(
        (on_spool := net_g.get(spool_id)) is not None and on_spool >= grams
        for spool_id, grams in reserved_g.items()
    )


def _store_not_accepted(session: Session, plan: NewPlan, at: datetime) -> None:
    """In the earlier versions. The owner's open proposal stays the open one."""
    waiting = plan_store.open_proposal(session)

    if waiting is not None:
        plan_rows.close(session, waiting.plan_id, PlanState.TURNED_DOWN, at)

    plan_id = plan_store.store_proposal(session, plan, at)
    plan_rows.close(session, plan_id, PlanState.TURNED_DOWN, at)

    if waiting is not None:
        plan_rows.open_again(session, waiting.plan_id, PlanState.PROPOSAL)


# --- The project ----------------------------------------------------------------------------------


def _add_project(
    session: Session, sample: SamplePlan, plates: Mapping[UUID, PlateRequirement]
) -> UUID:
    """As "Add models" makes it, without the optional parts and without an entry of its own."""
    # An earlier one with a print of the owner's own was kept, and is the owner's now.
    is_kept = session.get(ProjectRow, SAMPLE_PROJECT_ID, populate_existing=True) is not None
    project_id = new_id() if is_kept else SAMPLE_PROJECT_ID
    parts = [one for one in library.parts_of(session, sample.model_id) if one.best_revision]
    session.add(
        ProjectRow(id=project_id, model_id=sample.model_id, sets=1, created_at=sample.accepted_at)
    )
    session.flush()
    session.add_all(
        ProjectPartRow(
            project_id=project_id,
            part_id=part.part_id,
            revision_id=part.best_revision.revision_id,
            needed=part.quantity,
            kind=part.kind,
            is_included=part.kind is not PartKind.OPTIONAL,
        )
        for part in parts
        if part.best_revision is not None
    )
    begin_project(
        session,
        project_id,
        {part.best_revision.revision_id for part in parts if part.best_revision is not None},
        sample.accepted_at,
    )

    in_order = sorted(plates.values(), key=lambda one: one.slicer_plate_id)
    rows = [
        ProjectPlateRow(project_id=project_id, plate_id=plate.plate_id, copies=1, position=position)
        for position, plate in enumerate(in_order, start=1)
    ]
    session.add_all(rows)
    session.flush()

    for row in rows:
        match_copies(session, row, is_demo=True)

    # The test prints have a fit check, and everything else waits for it.
    kinds = {part.part_id: str(part.kind) for part in parts}
    on_plate = parts_on(session, in_order)
    tests = [row for row in rows if is_test_plate(on_plate[row.plate_id], kinds)]
    session.add_all(
        PlateLinkRow(before_id=test.id, after_id=other.id, kind=kind)
        for test in tests
        for other in rows
        if other not in tests
        for kind in LinkKind
    )
    session.flush()

    return project_id


# --- The plan -------------------------------------------------------------------------------------


def _values(session: Session) -> PlannerValues:
    """The settings of the design. Loading the demo changes none of the owner's."""
    return replace(
        preferences.get_preferences(session),
        weekday_hours=SAMPLE_WEEKDAY_HOURS,
        weekend_hours=SAMPLE_WEEKEND_HOURS,
        prints_may_run_overnight=True,
        avoid_night_ends=False,
        avoid_leftovers=False,
        swap_time_s=15 * 60,
        extra_percent=Decimal(8),
        extra_g=Decimal(3),
    )


def _plan_of(
    session: Session,
    sample: SamplePlan,
    plates: Mapping[UUID, PlateRequirement],
    project_id: UUID,
) -> NewPlan:
    settings = _values(session)
    policy = ReservePolicy(factor=1 + settings.extra_percent / 100, fixed_g=settings.extra_g)
    first_day = sample.bed_free_at.astimezone(local_timezone()).date() - timedelta(days=1)
    calendar = Calendar(operator_hours(settings, [], first_day, _DAYS), first_day, _DAYS)
    schedule = make_schedule(
        calendar,
        Bed(free_from=to_seconds(sample.bed_free_at), is_empty=False),
        [NextPrint(one.plate_id, plates[one.plate_id].duration_s) for one in sample.plates],
        settings.swap_time_s,
    )
    times = {one.key: one for one in schedule.prints}
    run_ids = {
        row.plate_id: row.id
        for row in session.scalars(select(RunRow).where(RunRow.project_id == project_id))
    }
    runs = []

    for place, one in enumerate(sample.plates, start=1):
        plate = plates[one.plate_id]
        timed = times[one.plate_id]
        taken_off = calendar.attended.fit(timed.end, settings.swap_time_s)
        [channel] = plate.channels
        runs.append(
            PlanRun(
                run_id=run_ids[one.plate_id],
                plate_id=one.plate_id,
                project_id=project_id,
                copy_number=1,
                try_number=1,
                is_demo=True,
                place=place,
                starts_at=to_instant(timed.start),
                ends_at=to_instant(timed.end),
                off_bed_at=None if taken_off is None else to_instant(taken_off.begin),
                estimate_id=plate.estimate_id,
                estimate_state=None if plate.state is None else plate.state.state,
                duration_s=plate.duration_s,
                lines=(
                    PlanLine(
                        channel=channel.channel,
                        spool_id=one.spool_id,
                        slot=one.slot,
                        takes_out_spool_id=one.takes_out_spool_id,
                        estimate_g=channel.grams,
                        reserved_g=reserve_grams(channel.grams, policy),
                    ),
                ),
            )
        )

    print_s = sum(run.duration_s or 0 for run in runs)
    swap_s = len(runs) * settings.swap_time_s
    ends = [one.end for one in schedule.prints]
    whole_s = max(ends) - to_seconds(sample.bed_free_at)
    last_end = to_instant(max(ends))

    return NewPlan(
        causes=(Cause(CauseCode.FIRST_PLAN),),
        basis=PlanBasis(_BASIS, {}),
        made_with=PlanMadeWith(preferences.get_preferences(session).version, settings),
        totals=PlanTotals(
            plates_planned=len(runs),
            plates_total=len(runs),
            reserved_g=sum((run.lines[0].reserved_g or _ZERO for run in runs), _ZERO),
            print_s=print_s,
            swap_s=swap_s,
            waiting_s=max(whole_s - print_s - swap_s, 0),
            visits=len(schedule.visits),
            night_ends=sum(calendar.sleep_at(end) is not None for end in ends),
            spool_loads=sample.spool_loads,
            last_print_ends_at=last_end,
            off_bed_at=None if schedule.off_bed is None else to_instant(schedule.off_bed),
            fastest_ends_at=last_end,
            fastest_visits=len(schedule.visits),
        ),
        runs=tuple(runs),
        is_proven=True,
        is_demo=True,
        draft_version=0,
    )


# --- What removing would take ---------------------------------------------------------------------


@dataclass(frozen=True)
class DemoPlans:
    # The sample plan is accepted now. It has no plates of the owner.
    has_sample_plan: bool
    # The owner's accepted plan. ``samples_in_it`` are the sample models that it holds: with one of
    # them it goes away as a whole (D9, "Removing").
    has_own_plan: bool
    samples_in_it: tuple[UUID, ...]


def lock_for_removal(session: Session) -> list[UUID]:
    """The first lock of the removal: no plan is made, accepted or changed until it is done.

    Returns the planned prints whose filament can come free, for whoever locks prints and spools.
    """
    plan_store.lock_planner(session)
    session.scalars(select(ProjectRow.id).order_by(ProjectRow.id).with_for_update()).all()
    plan = plan_store.accepted_plan(session)
    in_plan = {run.run_id for run in plan.runs} if plan is not None else set()

    return sorted({*in_plan, *holding.held_without_a_print(session)})


def count_plans(session: Session) -> DemoPlans:
    plan = plan_store.accepted_plan(session)

    if plan is None or plan.is_demo:
        return DemoPlans(has_sample_plan=plan is not None, has_own_plan=False, samples_in_it=())

    in_plan = {run.run_id for run in plan.runs}
    samples = {
        model_id
        for model_id in _sample_models(session)
        if in_plan & _runs_of_models(session, [model_id])
    }

    return DemoPlans(has_sample_plan=False, has_own_plan=True, samples_in_it=tuple(sorted(samples)))


# --- Taking it away -------------------------------------------------------------------------------


def remove_sample_plan(session: Session) -> None:
    """Takes the plan of the loader, its project and its reservations away, and nothing else. For
    loading it again; ``remove_demo_plans`` is for removing the demo.

    A later plan of the owner that has some of its plates loses those. What a print of it still
    holds goes with that print.
    """
    plan_store.lock_planner(session)
    project_ids = _sample_projects(session)
    run_ids = set(session.scalars(select(RunRow.id).where(RunRow.project_id.in_(project_ids))))
    accepted = plan_store.accepted_plan(session)

    if accepted is not None and {run.run_id for run in accepted.runs} & run_ids:
        hold_all(session, accepted)

        if {run.run_id for run in accepted.runs} <= run_ids:
            _release(session, run_ids)
        else:
            take_out_of_plan(session, APP, run_ids)
    else:
        _release(session, run_ids)

    # An undo then finds no plan before the owner's own (D9, "An accepted plan").
    with_sample = select(PlanRunRow.plan_id).where(PlanRunRow.run_id.in_(run_ids))
    with_others = select(PlanRunRow.plan_id).where(PlanRunRow.run_id.not_in(run_ids))
    _delete_plans(
        session,
        session.scalars(
            select(PlanRow.id).where(
                PlanRow.is_demo, PlanRow.id.in_(with_sample), PlanRow.id.not_in(with_others)
            )
        ).all(),
    )
    _remove_projects(session, project_ids)


def remove_demo_plans(session: Session) -> None:
    """Before the sample models go (D9, "Removing demo data"). A plan with a sample model in it goes
    as a whole, also one of the owner, and gives back what its waiting prints held. The projects of
    the owner's own models stay open, and not planned.

    What a print that started still holds goes with that print. No entry in the history: the demo
    module writes one for all of it.
    """
    plan_store.lock_planner(session)
    models = _sample_models(session)
    sample_runs = session.scalars(select(RunRow.id).where(RunRow.is_demo)).all()
    run_ids = {*_runs_of_models(session, models), *sample_runs}
    accepted = plan_store.accepted_plan(session)
    released = set(run_ids)

    if accepted is not None and _has_a_sample(accepted, run_ids):
        hold_all(session, accepted)
        released |= {run.run_id for run in accepted.runs}
        plan_rows.close(session, accepted.plan_id, PlanState.REMOVED, utc_now())

    _release(session, released)
    proposal = plan_store.open_proposal(session)

    if proposal is not None and _has_a_sample(proposal, run_ids):
        # The owner didn't turn it down, so it is no version either.
        plan_rows.close(session, proposal.plan_id, PlanState.REPLACED, utc_now())

    _delete_plans(session, session.scalars(select(PlanRow.id).where(PlanRow.is_demo)).all())
    _remove_projects(
        session,
        session.scalars(
            select(ProjectRow.id).where(
                ProjectRow.model_id.in_(models)
                | ProjectRow.id.in_(select(RunRow.project_id).where(RunRow.is_demo))
            )
        ).all(),
    )
    _remove_loose_prints(session)
    sample_spools = [one.spool_id for one in spools.list_stock(session) if one.simulated]
    session.execute(delete(ReminderRow).where(ReminderRow.spool_id.in_(sample_spools)))


def _sample_projects(session: Session) -> set[UUID]:
    """The project of the loader. It has another ID than usual when an earlier one was kept."""
    planned = session.scalars(
        select(RunRow.project_id)
        .join(PlanRunRow, PlanRunRow.run_id == RunRow.id)
        .join(PlanRow, PlanRow.id == PlanRunRow.plan_id)
        .where(PlanRow.basis_fingerprint == _BASIS)
    )

    return {SAMPLE_PROJECT_ID, *(one for one in planned if one is not None)}


def _sample_models(session: Session) -> set[UUID]:
    """Those that a planned print is of."""
    of_projects = session.scalars(select(ProjectRow.model_id)).all()
    of_plates = [plate.model_id for plate in _loose_plates(session).values()]
    found = library.model_summaries(session, sorted({*of_projects, *of_plates}))

    return {model.id for model in found if model.is_demo}


def _loose_plates(session: Session) -> dict[UUID, PlateRequirement]:
    """Of "Just print it": only the plate says which model it is of."""
    plate_ids = session.scalars(select(RunRow.plate_id).where(RunRow.project_id.is_(None))).all()

    return imports.plate_requirements(session, sorted(set(plate_ids)))


def _runs_of_models(session: Session, models: Collection[UUID]) -> set[UUID]:
    """Every planned print of these models, also the owner's own."""
    plates = _loose_plates(session)
    of_projects = session.scalars(
        select(RunRow.id)
        .join(ProjectRow, ProjectRow.id == RunRow.project_id)
        .where(ProjectRow.model_id.in_(models))
    )
    loose = session.scalars(select(RunRow).where(RunRow.project_id.is_(None)))

    return {
        *of_projects,
        *(
            run.id
            for run in loose
            if run.plate_id in plates and plates[run.plate_id].model_id in models
        ),
    }


def _has_a_sample(plan: StoredPlan, sample_runs: Collection[UUID]) -> bool:
    return any(run.is_demo or run.run_id in sample_runs for run in plan.runs)


def _release(session: Session, run_ids: Collection[UUID]) -> None:
    held = holding.held_without_a_print(session).keys() & set(run_ids)

    if held:
        move_reservations(session, APP, release=held, models=())


def _delete_plans(session: Session, plan_ids: Collection[UUID]) -> None:
    session.execute(
        update(PlanRow)
        .where(PlanRow.previous_plan_id.in_(plan_ids))
        .values(previous_plan_id=None)
        .execution_options(synchronize_session=False)
    )
    session.execute(delete(PlanRow).where(PlanRow.id.in_(plan_ids)))
    session.flush()
    session.expire_all()


def _remove_projects(session: Session, project_ids: Collection[UUID]) -> None:
    """One with a planned or real print of the owner's own stays, stopped."""
    runs = session.scalars(select(RunRow).where(RunRow.project_id.in_(project_ids))).all()
    own_runs = _with_own_print(session, runs) | {run.id for run in runs if not run.is_demo}
    kept = {run.project_id for run in runs if run.id in own_runs}
    # Without any planned print nobody can say that it is a sample.
    kept |= set(project_ids) - {run.project_id for run in runs}

    for project in session.scalars(
        select(ProjectRow)
        .where(ProjectRow.id.in_(kept), ProjectRow.state == OPEN)
        .execution_options(populate_existing=True)
    ):
        project.state = STOPPED
        project.stopped_at = utc_now()

    session.flush()
    session.execute(delete(ProjectRow).where(ProjectRow.id.in_(set(project_ids) - kept)))
    session.flush()
    session.expire_all()


def _remove_loose_prints(session: Session) -> None:
    runs = session.scalars(select(RunRow).where(RunRow.project_id.is_(None), RunRow.is_demo)).all()
    gone = {run.id for run in runs} - _with_own_print(session, runs)
    session.execute(delete(RunRow).where(RunRow.id.in_(gone)))
    session.flush()
    session.expire_all()


def _with_own_print(session: Session, runs: Collection[RunRow]) -> set[UUID]:
    return {
        one.planned_run_id
        for one in printer.attempts_for_runs(session, sorted(run.id for run in runs))
        if one.planned_run_id is not None and not one.simulated
    }
