"""The accepted plan that comes with the demo data (D5, "Sample data beside your own")."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityFilter
from filamentry.demo.data import at, fixed_id
from filamentry.demo.plan_data import load_plan
from filamentry.demo.seed import load_demo
from filamentry.planner import plan_store
from filamentry.planner import service as planner
from filamentry.planner.demo_plan import SAMPLE_PROJECT_ID
from filamentry.planner.models import ProjectRow, RunRow
from filamentry.planner.plan_contracts import PlanState
from filamentry.planner.plan_models import PlanRow
from filamentry.spools import service as spools
from tests.planner_scene import PLANNED, accepted_plan, times_of

pytestmark = pytest.mark.postgres

RESERVED = {"Black A": 174, "Black B": 150, "Black C": 162, "Black D": 158, "White": 565}


def reserved(session: Session) -> dict[str, int]:
    free = spools.free_filament(session)
    stock = {one.spool_id: one.label for one in spools.list_stock(session)}

    return {
        stock[spool_id]: int(one.reserved_g) for spool_id, one in free.items() if one.reserved_g
    }


def test_the_demo_has_the_plan_of_the_design(session: Session) -> None:
    """D5, criterion 1, and D9, criterion 6: accepted at 18:10, first plate at 19:16."""
    load_demo(session)
    plan = plan_store.accepted_plan(session)

    assert plan is not None
    assert (plan.is_demo, plan.accepted_at) == (True, at("2026-01-15 18:10"))
    assert len(plan.runs) == len(PLANNED)
    assert times_of(plan.runs[0].starts_at) == "Thu 19:16"
    assert times_of(plan.totals.last_print_ends_at) == "Mon 09:49"
    assert times_of(plan.totals.off_bed_at) == "Mon 18:00"
    assert (plan.totals.reserved_g, plan.totals.visits) == (1209, 7)
    assert reserved(session) == RESERVED
    assert not plan.made_with.settings.avoid_leftovers
    # Loading it doesn't change that setting.
    assert planner.get_preferences(session).avoid_leftovers


def test_its_entry_is_a_sample_that_names_the_grams(session: Session) -> None:
    load_demo(session)
    [entry], _ = activity.list_events(session, ActivityFilter(actions=("plan.accepted",)), limit=5)

    assert (entry.sample, entry.occurred_at) == (True, at("2026-01-15 18:10"))
    assert "NAS enclosure" in entry.summary


def test_beside_a_plan_of_the_owner_it_is_not_accepted(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D9, criterion 41. The plan of the scene stands for one of the owner's own."""
    load_demo(session)
    planner.remove_sample_plan(session)
    scene = accepted_plan_beside(session, monkeypatch)
    before = reserved(session)
    load_plan(session)
    accepted = plan_store.accepted_plan(session)
    states = session.scalars(select(PlanRow.state).order_by(PlanRow.state)).all()

    assert accepted is not None and accepted.plan_id == scene
    assert states == [PlanState.ACCEPTED, PlanState.TURNED_DOWN]
    assert reserved(session) == before


def accepted_plan_beside(session: Session, monkeypatch: pytest.MonkeyPatch) -> object:
    """Another accepted plan, without the sample project."""
    load_plan(session)
    plan = plan_store.accepted_plan(session)
    assert plan is not None
    # It isn't about the sample project any more, so the loader leaves it alone.
    others = ProjectRow(model_id=fixed_id("model:enclosure"), sets=1)
    session.add(others)
    session.flush()

    for run in session.scalars(select(RunRow).where(RunRow.project_id == SAMPLE_PROJECT_ID)):
        run.project_id = others.id

    session.flush()
    session.delete(session.get_one(ProjectRow, SAMPLE_PROJECT_ID))
    session.flush()

    return plan.plan_id


def test_removing_takes_the_plan_and_nothing_else(session: Session) -> None:
    load_demo(session)
    models = len(spools.list_stock(session))
    planner.remove_demo(session)

    assert plan_store.accepted_plan(session) is None
    assert reserved(session) == {}
    assert session.scalar(select(func.count()).select_from(PlanRow)) == 0
    assert session.get(ProjectRow, SAMPLE_PROJECT_ID) is None
    assert session.scalar(select(func.count()).select_from(RunRow)) == 0
    assert len(spools.list_stock(session)) == models
    assert planner.get_preferences(session).weekday_hours is None

    # A second time there is nothing to do.
    planner.remove_demo(session)


def test_removing_leaves_a_plan_without_sample_plates_alone(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)
    before = reserved(session)
    planner.remove_sample_plan(session)
    accepted = plan_store.accepted_plan(session)

    assert accepted is not None and accepted.plan_id == scene.plan_id
    assert reserved(session) == before
