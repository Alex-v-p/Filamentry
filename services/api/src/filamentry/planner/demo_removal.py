"""The sample hours, dates and plans of the demo data: loading the hours and dates, counting all of
it, and taking it away.

No history entry: the demo module writes one for loading and removing as a whole.
"""

from collections.abc import Collection
from dataclasses import dataclass, replace
from datetime import date
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP
from filamentry.core.clock import utc_now
from filamentry.core.errors import InvalidInputError
from filamentry.imports import service as imports
from filamentry.library.demo_removal import demo_revisions
from filamentry.planner import history_text, plan_store, preferences, stored_dates
from filamentry.planner.accepting import holding, plan_rows
from filamentry.planner.accepting.applying import hold_all, move_reservations
from filamentry.planner.contracts import (
    DateKind,
    DateValues,
    DemoHours,
    HourLine,
    HoursOwner,
    ProjectState,
    SampleHoursLoaded,
)
from filamentry.planner.models import DateRow, ProjectRow, RunRow
from filamentry.planner.plan_contracts import PlanState, StoredPlan
from filamentry.planner.plan_models import PlanRow, ReminderRow
from filamentry.spools import service as spools

SAMPLE_WEEKDAY_HOURS = (HourLine("07:00", "08:00"), HourLine("18:00", "23:00"))
SAMPLE_WEEKEND_HOURS = (HourLine("09:00", "23:00"),)

# Fixed IDs, so that loading twice adds nothing.
SAMPLE_DATES = {
    UUID("00000000-0000-7000-8000-0000000d9001"): DateValues(
        DateKind.AWAY, date(2026, 1, 24), "09:00", date(2026, 1, 25), "20:00"
    ),
    UUID("00000000-0000-7000-8000-0000000d9002"): DateValues(
        DateKind.HOME, date(2026, 1, 30), "08:00", date(2026, 1, 30), "23:00"
    ),
}


def load_sample_hours(session: Session) -> SampleHoursLoaded:
    """Never replaces hours the owner saved; sample dates that overlap other dates are left out."""
    row = preferences.lock_settings(session)
    current = preferences.settings_of(session, row)

    if current.hours_owner is None:
        sample = replace(
            current,
            weekday_hours=SAMPLE_WEEKDAY_HOURS,
            weekend_hours=SAMPLE_WEEKEND_HOURS,
        )
        source = preferences.sample_source(row.sample_removals)
        sources = dict.fromkeys(history_text.SWAP_HOURS, source)
        preferences.write_values(session, row, APP, sample, sources)

    skipped = 0

    for date_id, wanted in SAMPLE_DATES.items():
        if session.get(DateRow, date_id) is not None:
            continue

        try:
            stored_dates.check_fits(session, preferences.settings_of(session, row), wanted, None)
        except InvalidInputError:
            skipped += 1
            continue

        sample_row = DateRow(id=date_id)
        stored_dates.write_date(sample_row, wanted, is_demo=True)
        session.add(sample_row)
        session.flush()

    return SampleHoursLoaded(
        own_hours_kept=current.hours_owner == HoursOwner.OWNER, dates_skipped=skipped
    )


def remove_sample_hours(session: Session) -> None:
    """Hours and dates the owner saved stay; sample hours become "not set" again."""
    row = preferences.lock_settings(session)
    preferences.count_removal(session, row)

    if preferences.owner_of(row.hour_sources) == HoursOwner.DEMO:
        row.weekday_hours = None
        row.weekend_hours = None
        row.hour_sources = {}
        row.updated_by = APP.type

    session.execute(delete(DateRow).where(DateRow.is_demo))
    session.flush()


def count_demo(session: Session) -> DemoHours:
    owner = preferences.owner_of(preferences.read_settings(session).hour_sources)
    dates = select(func.count()).select_from(DateRow).where(DateRow.is_demo)

    return DemoHours(
        has_sample_hours=owner == HoursOwner.DEMO,
        sample_dates=session.scalar(dates) or 0,
        has_own_hours=owner == HoursOwner.OWNER,
    )


def remove_demo(session: Session) -> None:
    """Before every other module: it frees what is reserved, and asks which models are samples."""
    _remove_plans(session)
    remove_sample_hours(session)


# --- Plans ----------------------------------------------------------------------------------------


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

    model_of = _sample_runs(session)
    samples = {model_of[run.run_id] for run in plan.runs if run.run_id in model_of}

    return DemoPlans(has_sample_plan=False, has_own_plan=True, samples_in_it=tuple(sorted(samples)))


def _sample_runs(session: Session) -> dict[UUID, UUID]:
    """The planned prints of the sample models, with their model."""
    models = set(demo_revisions(session))
    of_projects = session.execute(
        select(RunRow.id, ProjectRow.model_id)
        .join(ProjectRow, ProjectRow.id == RunRow.project_id)
        .where(ProjectRow.model_id.in_(models))
    ).all()
    model_of = dict(of_projects)

    # "Just print it": only its plate says of which model it is.
    alone = session.execute(
        select(RunRow.id, RunRow.plate_id).where(RunRow.project_id.is_(None))
    ).all()
    plates = imports.plate_requirements(session, sorted({one.plate_id for one in alone}))

    for run_id, plate_id in alone:
        plate = plates.get(plate_id)

        if plate is not None and plate.model_id in models:
            model_of[run_id] = plate.model_id

    return model_of


def _remove_plans(session: Session) -> None:
    """Requires ``lock_for_removal``.

    A plan with a sample model in it goes, and what it reserved comes free. What a print that
    started or isn't confirmed holds stays held until the owner confirms it (I198).

    The owner's own project of a sample model is his: it is stopped and not deleted, as when a
    model is deleted for good.
    """
    samples = _sample_runs(session).keys()
    plan = plan_store.accepted_plan(session)

    if plan is not None:
        hold_all(session, plan)

    held = holding.held_without_a_print(session).keys()

    if plan is not None and _holds_a_sample(plan, samples):
        # Everything that waits for a start is reserved by this plan.
        move_reservations(session, APP, release=held, models=())
        plan_rows.close(session, plan.plan_id, PlanState.REMOVED, utc_now())
    elif held & samples:
        move_reservations(session, APP, release=held & samples, models=())

    proposal = plan_store.open_proposal(session)

    if proposal is not None and _holds_a_sample(proposal, samples):
        plan_rows.close(session, proposal.plan_id, PlanState.TURNED_DOWN, utc_now())

    sample_plans = select(PlanRow.id).where(PlanRow.is_demo)
    session.execute(
        update(PlanRow)
        .where(PlanRow.previous_plan_id.in_(sample_plans))
        .values(previous_plan_id=None)
    )
    session.execute(delete(PlanRow).where(PlanRow.is_demo))
    _remove_projects(session)
    session.expire_all()


def _holds_a_sample(plan: StoredPlan, sample_runs: Collection[UUID]) -> bool:
    return plan.is_demo or any(run.run_id in sample_runs for run in plan.runs)


def _remove_projects(session: Session) -> None:
    is_sample_run = select(RunRow.project_id).where(RunRow.is_demo, RunRow.project_id.is_not(None))
    is_own_run = select(RunRow.project_id).where(
        RunRow.is_demo.is_(False), RunRow.project_id.is_not(None)
    )
    # With an own print in it, it is the owner's, whatever else is in it.
    session.execute(
        delete(ProjectRow).where(ProjectRow.id.in_(is_sample_run), ProjectRow.id.not_in(is_own_run))
    )
    session.execute(delete(RunRow).where(RunRow.is_demo))
    session.execute(
        update(ProjectRow)
        .where(
            ProjectRow.model_id.in_(demo_revisions(session).keys()),
            ProjectRow.state == ProjectState.OPEN,
        )
        .values(state=ProjectState.STOPPED, stopped_at=utc_now())
    )
    sample_spools = [one.spool_id for one in spools.list_stock(session) if one.simulated]
    session.execute(delete(ReminderRow).where(ReminderRow.spool_id.in_(sample_spools)))
