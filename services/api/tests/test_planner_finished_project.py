"""A project that finishes by itself while the accepted plan still prints a plate of it, and the one
rule for an open fit check. Through the round of the worker, as in the app."""

from collections.abc import Callable, Mapping
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.signals import Provenance
from filamentry.library import service as library
from filamentry.planner import fit_checks, plan_store
from filamentry.planner.accepting import holding
from filamentry.planner.builds.adding import add_projects
from filamentry.planner.builds.following import part_edited
from filamentry.planner.follow.facts import PlanNow, read_plan_now
from filamentry.planner.jobs import follow_every_minute
from filamentry.planner.models import ProjectRow
from filamentry.planner.plan_contracts import FitCheckAnswer, PlanState
from filamentry.planner.problem.build import ask, planner_now
from filamentry.planner.schemas_builds import (
    FitAnswers,
    FitPartAnswer,
    FitPlateAnswer,
    NewProject,
)
from filamentry.planner.schemas_draft import PartChoice
from filamentry.spools.contracts import UsageLine
from tests.planner_scene import PLANNED
from tests.test_planner_builds_support import PartsScene, enclosure_with_parts
from tests.test_planner_calculate_support import PLANNER, calculate

pytestmark = pytest.mark.postgres

SPOOL_OF = {number: spool for number, spool, *_ in PLANNED} | {"12": "White"}
NEEDED = ("03", "04", "05", "06", "07", "08", "09", "10", "11")

type Round = Callable[[], None]


@pytest.fixture
def scene(session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> PartsScene:
    """Only the enclosure with parts is planned."""
    scene = enclosure_with_parts(session, monkeypatch)
    assert scene.base.project_id is not None
    scene.project(scene.base.project_id).state = "stopped"
    session.flush()

    return scene


@pytest.fixture
def minute(session: Session, session_factory: sessionmaker[Session]) -> Round:
    def follow() -> None:
        session.commit()
        follow_every_minute(session_factory)
        session.expire_all()

    return follow


def build_with_nut_holder(scene: PartsScene, *, another: bool = False) -> UUID:
    parts = [PartChoice(part_id=one, is_included=True) for one in scene.parts.values()]
    new = NewProject(model_id=scene.model_id, sets=1, parts=parts, is_another_one=another)

    return add_projects(scene.session, OWNER, [new]).project_ids[0]


def print_good(
    scene: PartsScene,
    project_id: UUID,
    number: str,
    started: str,
    good: Mapping[str, int] | None = None,
) -> None:
    """With little of its spool, so that enough stays for everything else."""
    spool_id = scene.base.spools[SPOOL_OF[number]]
    line = UsageLine(spool_id, 1, Decimal(1), Provenance.MANUAL)
    scene.print_plate(number, project_id, good=good, started=started, lines=(line,))


def print_all_but(scene: PartsScene, project_id: UUID, *left: str) -> None:
    done = [number for number in ("01", "02", *NEEDED) if number not in left]

    for hour, number in enumerate(done):
        print_good(scene, project_id, number, f"2026-01-14 {hour:02}:00")

    for number, names in (("01", ("Clip test", "Sleeve test")), ("02", ("Four-bay gauge",))):
        say_fits(scene, project_id, number, *names)


def say_fits(scene: PartsScene, project_id: UUID, number: str, *names: str) -> None:
    parts = [FitPartAnswer(part_id=scene.parts[one], answer=FitCheckAnswer.FITS) for one in names]
    plate = FitPlateAnswer(run_id=scene.run(project_id, number), parts=parts, reason=None)
    fit_checks.save_answers(scene.session, OWNER, FitAnswers(plates=[plate]))


def propose_and_accept(
    scene: PartsScene, client: TestClient, factory: sessionmaker[Session]
) -> dict[str, Any]:
    scene.session.commit()
    answer = calculate(client, factory)
    assert answer["outcome"] == "new_plan", answer
    path = f"{PLANNER}/proposals/{answer['proposal_id']}"
    page = client.get(path).json()
    accepted = client.post(f"{path}/accept", json={"basis": page["basis"]})
    assert accepted.status_code in (200, 201), accepted.text
    scene.session.expire_all()
    found: dict[str, Any] = accepted.json()

    return found


def plan_now(scene: PartsScene) -> PlanNow:
    now = read_plan_now(scene.session)
    assert now is not None

    return now


def to_print(scene: PartsScene) -> set[UUID]:
    return {run.run_id for run in plan_now(scene).to_print}


def held_for(scene: PartsScene) -> set[UUID]:
    return set(holding.held_without_a_print(scene.session))


def open_runs(scene: PartsScene) -> set[UUID]:
    return {run.run_id for run in ask(scene.session, planner_now(scene.session)).book.open_runs}


# --- A finished project ---------------------------------------------------------------------------


def test_an_optional_plate_of_a_finished_project_stands_under_next(
    scene: PartsScene,
    client: TestClient,
    session_factory: sessionmaker[Session],
    minute: Round,
) -> None:
    """D10: "A finished build stays finished when an optional part is planned later"."""
    session = scene.session
    project_id = build_with_nut_holder(scene)
    print_all_but(scene, project_id, "11")
    nut_holder = scene.run(project_id, "12")
    plan_id = UUID(propose_and_accept(scene, client, session_factory)["plan_id"])
    assert to_print(scene) == {scene.run(project_id, "11"), nut_holder}

    scene.base.set_clock("2026-01-15 23:30")
    print_good(scene, project_id, "11", "2026-01-15 19:00")
    minute()

    assert scene.project(project_id).state == "finished"
    assert to_print(scene) == {nut_holder}
    assert held_for(scene) == {nut_holder}
    page = client.get(f"{PLANNER}/page").json()
    assert page["state"] != "finished"
    assert page["headline"]["code"] != "all_printed"

    # A new calculation keeps it too.
    assert open_runs(scene) == {nut_holder}
    session.commit()
    assert calculate(client, session_factory)["outcome"] != "nothing_to_plan"

    scene.base.set_clock("2026-01-16 12:00")
    print_good(scene, project_id, "12", "2026-01-16 08:00")
    minute()
    plan = plan_store.read_plan(session, plan_id)
    assert plan is not None
    assert plan.state is PlanState.FINISHED
    assert held_for(scene) == set()


def test_a_plan_with_a_plate_of_a_finished_project_can_be_undone(
    scene: PartsScene,
    client: TestClient,
    session_factory: sessionmaker[Session],
    minute: Round,
) -> None:
    project_id = build_with_nut_holder(scene)
    print_all_but(scene, project_id, "11")
    nut_holder = scene.run(project_id, "12")
    first = propose_and_accept(scene, client, session_factory)
    scene.base.set_clock("2026-01-15 23:30")
    print_good(scene, project_id, "11", "2026-01-15 19:00")
    minute()

    other_id = scene.build(another=True)
    print_all_but(scene, other_id, "10")
    second = propose_and_accept(scene, client, session_factory)
    assert held_for(scene) == {nut_holder, scene.run(other_id, "10")}

    undone = client.post(f"{PLANNER}/undo/{second['event_id']}")
    assert undone.status_code == 200, undone.text
    scene.session.expire_all()
    assert str(plan_now(scene).plan.plan_id) == first["plan_id"]
    assert held_for(scene) == {nut_holder}

    again = client.post(f"{PLANNER}/undo/{undone.json()['event_id']}")
    assert again.status_code == 200, again.text
    scene.session.expire_all()
    assert held_for(scene) == {nut_holder, scene.run(other_id, "10")}


def test_a_lower_number_leaves_the_accepted_plan_as_it_is(
    scene: PartsScene,
    client: TestClient,
    session_factory: sessionmaker[Session],
    minute: Round,
) -> None:
    """D10, criterion 48, when the project is finished by it: the plate gives spares."""
    session = scene.session
    project_id = scene.build()
    print_all_but(scene, project_id, "09")
    rails = scene.run(project_id, "09")
    plan_id = UUID(propose_and_accept(scene, client, session_factory)["plan_id"])

    library.update_part(session, OWNER, scene.parts["Drive rail"], quantity=6)
    part_edited(session, scene.model_id, scene.parts["Drive rail"])
    minute()

    assert scene.project(project_id).state == "finished"
    assert to_print(scene) == {rails}
    assert held_for(scene) == {rails}
    # Nobody needs it, so a new plan is made without it.
    assert open_runs(scene) == set()

    scene.base.set_clock("2026-01-15 23:30")
    print_good(scene, project_id, "09", "2026-01-15 19:00")
    minute()
    plan = plan_store.read_plan(session, plan_id)
    assert plan is not None
    assert plan.state is PlanState.FINISHED
    assert scene.part(project_id, "Drive rail").spare == 2


# --- An open fit check ----------------------------------------------------------------------------


def waits_for(scene: PartsScene, project_id: UUID, number: str) -> tuple[bool, bool, bool]:
    """Whether the frame still waits for this test: by the plan, a calculation, and the page."""
    session = scene.session
    session.expire_all()
    test_id, frame_id = scene.run(project_id, number), scene.run(project_id, "04")
    now = plan_now(scene)
    [frame] = [run for run in now.plan.runs if run.run_id == frame_id]
    checks = fit_checks.ProjectChecks(session, session.get_one(ProjectRow, project_id))
    [test] = [run for run in checks.runs if run.id == test_id]

    return (
        now.fit_check_before(frame) is not None,
        # After a partly good print this can be its second try.
        ask(session, planner_now(session)).book.fit_check_before(frame_id) is not None,
        not checks.fits(test),
    )


@pytest.mark.parametrize(
    ("good", "after_one"),
    [
        ({"Clip test": 1, "Sleeve test": 1}, True),
        # Nobody can say whether a failed piece fits.
        ({"Clip test": 1, "Sleeve test": 0}, False),
    ],
)
def test_the_plan_the_calculation_and_the_page_agree_about_a_fit_check(
    scene: PartsScene,
    client: TestClient,
    session_factory: sessionmaker[Session],
    good: dict[str, int],
    after_one: bool,
) -> None:
    project_id = scene.build()
    print_good(scene, project_id, "02", "2026-01-14 08:00")
    say_fits(scene, project_id, "02", "Four-bay gauge")
    propose_and_accept(scene, client, session_factory)
    scene.base.set_clock("2026-01-15 23:30")
    print_good(scene, project_id, "01", "2026-01-15 19:00", good)
    assert waits_for(scene, project_id, "01") == (True, True, True)

    say_fits(scene, project_id, "01", "Clip test")
    assert waits_for(scene, project_id, "01") == (after_one, after_one, after_one)

    if after_one:
        say_fits(scene, project_id, "01", "Clip test", "Sleeve test")
        assert waits_for(scene, project_id, "01") == (False, False, False)
