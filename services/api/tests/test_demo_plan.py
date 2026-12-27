"""The accepted plan that comes with the demo data (D5, "Sample data beside your own")."""

from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityFilter
from filamentry.demo.data import at
from filamentry.demo.plan_data import load_plan
from filamentry.demo.seed import load_demo
from filamentry.planner import plan_store
from filamentry.planner import service as planner
from filamentry.planner.demo_plan import SAMPLE_PROJECT_ID
from filamentry.planner.models import ProjectRow, RunRow
from filamentry.planner.plan_contracts import PlanState
from filamentry.planner.plan_models import PlanRow
from filamentry.planner.port import PlannerPort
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
    assert (plan.totals.reserved_g, plan.totals.visits) == (Decimal(1209), 7)
    assert reserved(session) == RESERVED
    assert not plan.made_with.settings.avoid_leftovers
    # Loading it doesn't change that setting.
    assert planner.get_preferences(session).avoid_leftovers


def test_its_entry_is_a_sample_that_names_the_grams(session: Session) -> None:
    load_demo(session)
    [entry], _ = activity.list_events(session, ActivityFilter(actions=("plan.accepted",)), limit=5)

    assert (entry.sample, entry.occurred_at) == (True, at("2026-01-15 18:10"))
    assert "NAS enclosure" in entry.summary


def test_beside_another_accepted_plan_it_is_not_accepted(session: Session) -> None:
    """D9, criterion 41: it stands among the earlier versions and reserves nothing."""
    load_demo(session)
    other = plan_store.accepted_plan(session)
    assert other is not None
    before = reserved(session)
    # Without the project of the demo the loader can't take the accepted plan for its own.
    session.delete(session.get_one(ProjectRow, SAMPLE_PROJECT_ID))
    session.flush()
    session.expire_all()

    load_plan(session)
    accepted = plan_store.accepted_plan(session)
    states = session.scalars(select(PlanRow.state).order_by(PlanRow.state)).all()

    assert accepted is not None and accepted.plan_id == other.plan_id
    assert states == [PlanState.ACCEPTED, PlanState.TURNED_DOWN]
    assert reserved(session) == before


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


def test_everything_else_waits_for_the_two_test_prints(session: Session) -> None:
    load_demo(session)
    plan = plan_store.accepted_plan(session)
    assert plan is not None
    port = PlannerPort()
    first, second, third, *_ = plan.runs

    assert len(port.waiting_for_fit(session, first.run_id)) == 9
    assert len(port.waiting_for_fit(session, second.run_id)) == 9
    assert port.waiting_for_fit(session, third.run_id) == ()
