"""Adding models, the list to choose from, and the page with projects."""

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.imports.contracts import EstimateState
from filamentry.library import service as library
from filamentry.library.contracts import NewModel
from filamentry.planner import add_models
from filamentry.planner import service as planner
from filamentry.planner.builds import listing, pieces
from filamentry.planner.builds.adding import add_projects
from filamentry.planner.builds.links import Links
from filamentry.planner.contracts import ModelNeeds
from filamentry.planner.models import ProjectRow
from filamentry.planner.plan_contracts import Forecast, ForecastRun, PlanRefusal
from filamentry.planner.schemas_builds import (
    AddModelsFilter,
    ModelToAdd,
    NewProject,
    OlderPiecesAnswer,
    ProjectFilter,
    ProjectSort,
    ProjectStatus,
    ProjectsView,
)
from tests.planner_scene import PLANNED, PlannerScene, saturday_evening
from tests.test_planner_builds_support import PartsScene, enclosure_with_parts

pytestmark = pytest.mark.postgres

PROJECTS = "/api/v1/planner/projects"


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> PartsScene:
    return enclosure_with_parts(session, monkeypatch)


def body(scene: PartsScene) -> dict[str, Any]:
    parts = [one.model_dump(mode="json") for one in scene.choices()]

    return {"models": [{"model_id": str(scene.model_id), "sets": 1, "parts": parts}]}


def count_projects(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(ProjectRow)) or 0


# --- Adding ---------------------------------------------------------------------------------------


def test_all_models_are_added_or_none(scene: PartsScene) -> None:
    """D5, criterion 32."""
    empty = library.create_model(scene.session, OWNER, NewModel("Only a link")).model_id
    models = [
        NewProject(model_id=scene.model_id, parts=scene.choices()),
        NewProject(model_id=empty),
    ]
    before = count_projects(scene.session)

    with pytest.raises(ConflictError) as refused, scene.session.begin_nested():
        add_projects(scene.session, OWNER, models)

    assert refused.value.code == "no_file"
    assert count_projects(scene.session) == before


def test_the_same_request_twice_adds_once(scene: PartsScene, client: TestClient) -> None:
    """D5, criterion 32."""
    scene.session.commit()
    before = count_projects(scene.session)
    headers = {"Idempotency-Key": str(uuid4())}

    with ThreadPoolExecutor(2) as pool:
        answers = list(
            pool.map(lambda _: client.post(PROJECTS, json=body(scene), headers=headers), range(2))
        )

    assert [one.status_code for one in answers] == [201, 201]
    assert answers[0].json() == answers[1].json()
    scene.session.expire_all()
    assert count_projects(scene.session) == before + 1


def test_an_open_project_gets_more_copies(scene: PartsScene) -> None:
    project_id = scene.build()

    assert scene.build() == project_id
    now = scene.progress(project_id)
    assert (scene.project(project_id).sets, now.pieces_needed, now.plates_total) == (2, 28, 20)
    assert scene.build(another=True) != project_id


def test_a_model_with_parts_needs_a_choice(scene: PartsScene) -> None:
    with pytest.raises(ConflictError) as refused:
        add_projects(scene.session, OWNER, [NewProject(model_id=scene.model_id)])

    assert refused.value.code == "several_parts"


def test_test_prints_go_first_with_a_fit_check(scene: PartsScene) -> None:
    project_id = scene.build()
    links = Links.read(scene.session, project_id)
    tests = {scene.plates["01"], scene.plates["02"]}

    assert links.checks_before(scene.plates["04"]) == tests
    assert links.after(scene.plates["04"]) == tests
    assert links.checks_before(scene.plates["02"]) == set()


def test_the_tenth_open_build_is_refused(scene: PartsScene) -> None:
    for _ in range(9):
        scene.build(another=True)

    with pytest.raises(ConflictError) as refused:
        scene.build(another=True)

    assert refused.value.code == "too_many_builds"


# --- Pieces printed before the first build --------------------------------------------------------


def answer(scene: PartsScene, *, use_them: bool, offered: int = 1) -> OlderPiecesAnswer:
    return OlderPiecesAnswer(
        revision_id=scene.revisions["Frame"], use_them=use_them, offered=offered
    )


def test_nothing_is_made_until_the_question_is_answered(
    scene: PartsScene, client: TestClient
) -> None:
    """D10, criterion 54."""
    scene.print_plate("04")
    scene.session.commit()
    before = count_projects(scene.session)

    asked = client.get(f"/api/v1/planner/models/{scene.model_id}/printed-before")
    refused = client.post(PROJECTS, json=body(scene), headers={"Idempotency-Key": str(uuid4())})

    assert asked.status_code == 200
    [question] = asked.json()["questions"]
    assert (question["part_name"], question["pieces"], question["is_in_use"]) == ("Frame", 1, True)
    assert (refused.status_code, refused.json()["code"]) == (409, "pieces_not_answered")
    assert refused.json()["context"]["questions"] == [question]
    scene.session.expire_all()
    assert count_projects(scene.session) == before


@pytest.mark.parametrize(("use_them", "ready"), [(True, 1), (False, 0)])
def test_the_answer_is_stored_with_the_new_project(
    scene: PartsScene, use_them: bool, ready: int
) -> None:
    """D10, criterion 54."""
    scene.print_plate("04")
    project_id = scene.build(answers=[answer(scene, use_them=use_them)])

    assert scene.progress(project_id).pieces_ready == ready
    assert pieces.printed_before(scene.session, [project_id]) == []


def test_fewer_pieces_than_the_owner_saw_make_nothing(scene: PartsScene) -> None:
    scene.print_plate("04")
    scene.build(answers=[answer(scene, use_them=True)])
    before = count_projects(scene.session)

    with pytest.raises(ConflictError) as refused, scene.session.begin_nested():
        scene.build(another=True, answers=[answer(scene, use_them=True)])

    assert refused.value.code == PlanRefusal.PIECES_TAKEN
    assert refused.value.context["questions"] == []
    assert count_projects(scene.session) == before


# --- The list to choose from ----------------------------------------------------------------------


def test_the_list_counts_every_filter_whatever_is_shown(scene: PartsScene) -> None:
    session = scene.session
    library.create_model(session, OWNER, NewModel("Only a link"))
    scene.build()
    found = add_models.models_to_add(
        session, search="", chosen=AddModelsFilter.HAS_ESTIMATE, limit=24, offset=0
    )
    by_name = {
        one.name: one
        for one in add_models.models_to_add(
            session, search="", chosen=AddModelsFilter.ALL, limit=24, offset=0
        ).items
    }

    assert found.all == len(by_name)
    assert found.total == found.has_estimate
    assert "Only a link" not in {one.name for one in found.items}
    link = by_name["Only a link"]
    assert (link.can_be_added, link.grams, link.duration_s) == (False, None, None)
    parts = by_name["Parts enclosure"]
    assert (parts.has_several_parts, parts.is_in_plan, parts.plates) == (True, True, 12)


@pytest.mark.parametrize("state", [EstimateState.OLD, EstimateState.NOT_CONFIRMED])
def test_figures_that_arent_current_are_no_estimate(
    scene: PartsScene, monkeypatch: pytest.MonkeyPatch, state: EstimateState
) -> None:
    """D5, criterion 65. Only the state of the figures is replaced."""
    model_needs = planner.model_needs

    def with_state(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, ModelNeeds]:
        return {
            model_id: replace(
                one, plates=tuple(replace(plate, estimate_state=state) for plate in one.plates)
            )
            for model_id, one in model_needs(session, model_ids).items()
        }

    def in_list(chosen: AddModelsFilter) -> dict[UUID, ModelToAdd]:
        found = add_models.models_to_add(
            scene.session, search="", chosen=chosen, limit=24, offset=0
        )

        return {one.model_id: one for one in found.items}

    assert scene.model_id in in_list(AddModelsFilter.HAS_ESTIMATE)
    monkeypatch.setattr(planner, "model_needs", with_state)

    assert in_list(AddModelsFilter.HAS_ESTIMATE) == {}
    assert in_list(AddModelsFilter.FITS_FILAMENT) == {}
    listed_model = in_list(AddModelsFilter.ALL)[scene.model_id]
    assert (listed_model.estimate_state, listed_model.grams, listed_model.duration_s) == (
        state,
        None,
        None,
    )


# --- The projects page ----------------------------------------------------------------------------


def listed(session: Session, shown: ProjectFilter = ProjectFilter.OPEN) -> ProjectsView:
    return listing.list_projects(
        session, shown=shown, sort=ProjectSort.NEXT_PRINT, limit=24, offset=0
    )


def planned_order(scene: PlannerScene) -> Forecast:
    """A stand-in for the forecast, which another part of the planner works out."""
    now = scene.printer.clock_at
    assert scene.plan_id is not None
    assert now is not None
    runs = tuple(
        ForecastRun(
            run_id,
            place,
            None,
            None,
            None,
            None,
            number in ("01", "02", "10", "04", "03"),
            number in ("01", "02", "10", "04"),
        )
        for place, (number, run_id) in enumerate(
            ((number, scene.runs[number]) for number, *_ in PLANNED), start=1
        )
    )

    return Forecast(
        scene.plan_id,
        now,
        False,
        None,
        runs,
        (),
        None,
        None,
        None,
    )


def test_a_project_with_a_print_to_confirm_needs_you(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = saturday_evening(session, monkeypatch)
    monkeypatch.setattr(listing, "forecast", lambda _: planned_order(scene))
    found = listed(session)
    [project] = found.items

    assert project.status is ProjectStatus.TO_CONFIRM
    assert (found.open, found.needs_you, found.finished) == (1, 1, 0)
    assert project.next_print is not None
    assert project.next_print.name == "Upper panel"
    assert (project.next_start_at, project.ends_at) == (None, None)
    assert (project.progress.plates_done, project.progress.plates_total) == (3, 11)


def test_a_project_without_a_plan_is_not_planned(scene: PartsScene) -> None:
    project_id = scene.build()
    found = {one.project_id: one for one in listed(scene.session).items}

    assert found[project_id].status in (ProjectStatus.NOT_PLANNED, ProjectStatus.FITS_NOW)
    assert found[project_id].next_print is None
    assert listed(scene.session, ProjectFilter.FINISHED).items == []


def test_every_page_answers_over_http(scene: PartsScene, client: TestClient) -> None:
    project_id = scene.build()
    scene.session.commit()
    planner = "/api/v1/planner"
    paths = [
        "/draft",
        "/edit",
        "/projects?show=needs_you&sort=deadline",
        f"/projects/{project_id}/progress",
        "/fit",
        f"/models/{scene.model_id}/printed-before?sets=2&part={scene.parts['Frame']}",
        f"/fit?plate={scene.plates['04']}",
        "/add/models?q=enclosure&filter=fits_filament",
    ]

    assert {path: client.get(f"{planner}{path}").status_code for path in paths} == dict.fromkeys(
        paths, 200
    )
    assert client.get(f"{planner}/projects/{uuid4()}/progress").status_code == 404
