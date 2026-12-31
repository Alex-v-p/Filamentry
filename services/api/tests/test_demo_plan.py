"""The accepted plan that comes with the demo data (D5, "Sample data beside your own")."""

from dataclasses import dataclass, replace
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.core.clock import utc_now
from filamentry.core.signals import Provenance
from filamentry.demo.data import at
from filamentry.demo.plan_data import load_plan
from filamentry.demo.seed import load_demo
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, NewPlate, PlateContent
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewRevision
from filamentry.planner import plan_store
from filamentry.planner import service as planner
from filamentry.planner.accepting import holding
from filamentry.planner.contracts import NewPlanItem
from filamentry.planner.demo_plan import SAMPLE_PROJECT_ID
from filamentry.planner.models import ProjectRow, RunRow
from filamentry.planner.plan_contracts import PlanRun, PlanState
from filamentry.planner.plan_models import PlanRow
from filamentry.planner.port import PlannerPort
from filamentry.planner.removing import remove_plan
from filamentry.printer import attempts
from filamentry.printer import service as printer
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState, OwnerResult
from filamentry.printer.models import Attempt
from filamentry.printer.saved_form import Confirmation
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading, NewSpool, SpoolDescription
from filamentry.spools.contracts import UsageLine
from tests.filament_scene import follow
from tests.planner_scene import PLANNED, PlannerScene, accepted_plan, open_project, times_of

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


def test_its_plates_offer_their_planned_print_only_beside_the_recorded_demo(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With another source a print of a sample model is the owner's: it fills no sample plate."""
    load_demo(session)
    plan = plan_store.accepted_plan(session)
    assert plan is not None
    plate_id = plan.runs[0].plate_id
    assert plate_id is not None

    assert PlannerPort().effects_of_figures(session, [plate_id]) == {}

    follow(monkeypatch, is_demo=True)

    assert plate_id in PlannerPort().effects_of_figures(session, [plate_id])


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

    # The plan can be removed while the first one prints. The question stays.
    remove_plan(session, OWNER, plan.plan_id)
    waiting = port.waiting_for_fit(session, first.run_id)

    assert len(waiting) == 9
    assert {(one.place, one.starts_at, one.lines) for one in waiting} == {(0, None, ())}
    assert port.waiting_for_fit(session, third.run_id) == ()


# --- Loading it again -----------------------------------------------------------------------------


def test_a_spool_with_too_little_on_it_leaves_the_plan_not_accepted(session: Session) -> None:
    load_demo(session)
    planner.remove_sample_plan(session)
    [black_b] = [one for one in spools.list_stock(session) if one.label == "Black B"]
    spools.record_reading(session, OWNER, black_b.spool_id, NewReading(rough_net_g=Decimal(40)))

    load_plan(session)

    assert plan_store.accepted_plan(session) is None
    assert session.scalars(select(PlanRow.state)).all() == [PlanState.TURNED_DOWN]
    assert reserved(session) == {}


def test_a_sample_project_that_was_kept_is_no_obstacle(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    follow(monkeypatch, is_demo=True)
    load_demo(session)
    plan = plan_store.accepted_plan(session)
    assert plan is not None
    [line] = plan.runs[0].lines
    assert line.spool_id is not None
    attempt = attempts.log(
        session,
        OWNER,
        NewAttempt(
            AttemptState.SUCCEEDED,
            plate_id=plan.runs[0].plate_id,
            planned_run_id=plan.runs[0].run_id,
            started_at=at("2026-01-15 19:16"),
            ended_at=at("2026-01-15 20:16"),
            form=Confirmation(
                result=OwnerResult.GOOD,
                lines=(UsageLine(line.spool_id, 1, Decimal(1), Provenance.MANUAL),),
            ),
        ),
        "own print of a sample plate",
    )
    # As a print of the owner's own printer is stored.
    session.get_one(Attempt, attempt.id).simulated = False
    session.flush()

    for _ in range(2):
        planner.remove_sample_plan(session)
        kept = session.scalars(select(ProjectRow)).all()
        assert [(one.id, one.state) for one in kept] == [(SAMPLE_PROJECT_ID, "stopped")]

        load_plan(session)
        again = plan_store.accepted_plan(session)
        assert again is not None
        assert SAMPLE_PROJECT_ID not in {run.project_id for run in again.runs}


# --- Removing the demo with a plan of the owner's -------------------------------------------------


@dataclass(frozen=True)
class OwnThing:
    project_id: UUID
    run: PlanRun
    spool_id: UUID


def own_thing(scene: PlannerScene) -> OwnThing:
    """A model of the owner with one plate on the planning list, and a spool for it."""
    session = scene.session
    model = library.create_model(session, OWNER, NewModel("Desk hook"))
    revision_id = library.add_revision(session, OWNER, NewRevision(model.part_id, "1"))
    plate_id = imports.create_plate(
        session,
        OWNER,
        NewPlate(
            model_id=model.model_id,
            name="Hook",
            contents=(PlateContent(revision_id, 1),),
            channels=(ChannelRequirement(1, "PETG", "Grey", None, Decimal(20)),),
            total_grams=Decimal(20),
            duration_s=3600,
            slicer_plate_id="1",
            provenance=Provenance.SLICER,
        ),
    )
    spool_id = spools.add_spool(
        session,
        OWNER,
        NewSpool(
            SpoolDescription("Grey", "PETG", colour_name="Grey"),
            NewReading(rough_net_g=Decimal(500)),
        ),
    )
    added = planner.add_item(session, OWNER, NewPlanItem(model.model_id, (plate_id,)))
    template = scene.new_plan().runs[-1]
    figures = imports.plate_requirements(session, [plate_id])[plate_id]
    run = replace(
        template,
        run_id=added.run_ids[0],
        plate_id=plate_id,
        project_id=added.project_id,
        is_demo=False,
        place=12,
        estimate_id=figures.estimate_id,
        lines=(
            replace(
                template.lines[0],
                spool_id=spool_id,
                estimate_g=Decimal(20),
                reserved_g=Decimal(25),
            ),
        ),
    )

    return OwnThing(added.project_id, run, spool_id)


def accept(scene: PlannerScene, *runs: PlanRun) -> UUID:
    session = scene.session
    plan = replace(scene.new_plan(), runs=runs, is_demo=all(run.is_demo for run in runs))
    now = printer.source_state(session).now
    plan_store.lock_planner(session)
    plan_id = plan_store.store_proposal(session, plan, now)
    spools.replace_reservations(
        session, OWNER, release_runs=[], reserve=holding.lines_to_reserve(session, plan.runs)
    )
    plan_store.mark_accepted(session, plan_id, now)

    return plan_id


def test_a_plan_of_other_sample_models_goes_with_the_demo(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    accepted_plan(session, monkeypatch)
    planner.remove_demo(session)

    assert plan_store.accepted_plan(session) is None
    assert reserved(session) == {}
    assert session.scalar(select(func.count()).select_from(RunRow)) == 0


def test_a_plan_of_the_owner_with_a_sample_model_goes_and_the_own_model_stays(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = open_project(session, monkeypatch)
    own = own_thing(scene)
    plan_id = accept(scene, *scene.new_plan().runs, own.run)
    assert reserved(session) == {**RESERVED, "Grey": 25}

    planner.remove_demo(session)
    plan = plan_store.read_plan(session, plan_id)

    assert plan is not None and plan.state is PlanState.REMOVED
    assert plan_store.accepted_plan(session) is None
    assert reserved(session) == {}
    # Only the project of the owner's own model is left, open and with its print.
    assert [(one.id, one.state) for one in session.scalars(select(ProjectRow))] == [
        (own.project_id, "open")
    ]
    assert session.scalars(select(RunRow.id)).all() == [own.run.run_id]


def test_what_a_started_print_holds_stays_when_its_plan_goes(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D9 (I198): until the owner confirms it."""
    scene = open_project(session, monkeypatch)
    own = own_thing(scene)
    accept(scene, *scene.new_plan().runs, own.run)
    attempts.log(
        session,
        OWNER,
        NewAttempt(
            AttemptState.RUNNING,
            plate_id=own.run.plate_id,
            planned_run_id=own.run.run_id,
            started_at=utc_now() - timedelta(minutes=30),
            form=Confirmation(lines=(UsageLine(own.spool_id, 1, None, Provenance.MANUAL),)),
        ),
        "own print",
    )

    planner.remove_demo(session)

    assert reserved(session) == {"Grey": 25}


def test_a_plan_of_own_models_stays_when_the_demo_goes(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = open_project(session, monkeypatch)
    own = own_thing(scene)
    plan_id = accept(scene, own.run)

    planner.remove_demo(session)
    plan = plan_store.accepted_plan(session)

    assert plan is not None and plan.plan_id == plan_id
    assert reserved(session) == {"Grey": 25}
    assert [one.id for one in session.scalars(select(ProjectRow))] == [own.project_id]
