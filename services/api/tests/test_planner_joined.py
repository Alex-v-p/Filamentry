"""Rules that two parts of the planner share: what is calculated is what accepting stores."""

from collections import Counter
from dataclasses import replace
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.planner import draft, plan_store
from filamentry.planner.accepting import accept as accepting
from filamentry.planner.builds import pieces, runs
from filamentry.planner.models import ProjectPlateRow, RunRow
from filamentry.planner.plan_contracts import PrintedBefore
from filamentry.planner.problem.build import ask, planner_now
from filamentry.planner.schemas_builds import PiecesFailed
from filamentry.planner.schemas_draft import PartsChange
from filamentry.printer import service as printer
from tests.planner_scene import accepted_plan
from tests.test_planner_accept_support import new_desk
from tests.test_planner_builds_support import PartsScene, enclosure_with_parts

pytestmark = pytest.mark.postgres


@pytest.fixture
def scene(session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> PartsScene:
    return enclosure_with_parts(session, monkeypatch)


def planned_copies(scene: PartsScene, project_id: UUID) -> Counter[UUID]:
    book = ask(scene.session, planner_now(scene.session)).book

    return Counter(run.plate_id for run in book.open_runs if run.project_id == project_id)


def choose(scene: PartsScene, project_id: UUID, sets: int) -> None:
    change = PartsChange(
        kind="parts",  # type: ignore[arg-type]
        project_id=project_id,
        sets=sets,
        parts=scene.choices("Rear sleeve"),
    )
    draft.change_draft(scene.session, [change])


def test_other_parts_are_calculated_with_the_copies_that_accepting_stores(
    scene: PartsScene,
) -> None:
    """The extra copy that the owner asked for stays."""
    project_id = scene.build()
    row = scene.session.scalars(
        select(ProjectPlateRow).where(
            ProjectPlateRow.project_id == project_id,
            ProjectPlateRow.plate_id == scene.plates["04"],
        )
    ).one()
    row.copies = 2
    scene.session.flush()
    choose(scene, project_id, sets=2)
    calculated = planned_copies(scene, project_id)

    plan_store.lock_planner(scene.session)
    draft.store_in_projects(scene.session, draft.used_changes(scene.session))
    stored = scene.session.scalars(select(RunRow.plate_id).where(RunRow.project_id == project_id))

    assert calculated[scene.plates["04"]] == 3
    assert calculated[scene.plates["05"]] == 0
    # The copies of a plate that went out are kept aside, and aren't planned either.
    assert calculated == planned_copies(scene, project_id)
    assert calculated.keys() <= set(stored)


def test_a_copy_that_got_another_number_keeps_its_id_to_itself(scene: PartsScene) -> None:
    """The third copy was made with the ID of copy 3 and is the first one now."""
    project_id = scene.build()
    row = scene.session.scalars(
        select(ProjectPlateRow).where(
            ProjectPlateRow.project_id == project_id,
            ProjectPlateRow.plate_id == scene.plates["04"],
        )
    ).one()
    [first] = runs.runs_of(scene.session, project_id, row.plate_id)
    first.id = runs.run_id_of(project_id, row.plate_id, 3, 1)
    row.copies = 3
    scene.session.flush()
    calculated = {
        run.run_id
        for run in ask(scene.session, planner_now(scene.session)).book.open_runs
        if run.plate_id == row.plate_id
    }

    runs.match_copies(scene.session, row, is_demo=True)
    stored = {run.id for run in runs.runs_of(scene.session, project_id, row.plate_id)}

    assert len(stored) == 3
    assert calculated == stored


def test_an_older_piece_that_failed_is_planned_again(scene: PartsScene) -> None:
    project_id = scene.build()
    printed = scene.print_plate("04")
    frame = scene.revisions["Frame"]
    pieces.take_printed_before(scene.session, [PrintedBefore(project_id, frame, True, 1)])
    before = planned_copies(scene, project_id)[scene.plates["04"]]

    failed = PiecesFailed(attempt_id=printed.id, revision_id=frame, count=1)
    pieces.mark_failed(scene.session, OWNER, failed)

    assert before == 0
    assert planned_copies(scene, project_id)[scene.plates["04"]] == 1


def test_an_earlier_version_gives_the_order_to_stay_near(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    accepted_plan(session, monkeypatch)
    now = planner_now(session)
    plan = plan_store.accepted_plan(session)
    assert plan is not None
    last = max(run.place for run in plan.runs if run.place is not None)
    earlier = replace(
        plan,
        runs=tuple(
            replace(run, place=None if run.place is None else last + 1 - run.place)
            for run in plan.runs
        ),
    )

    def places(**options: object) -> dict[str, int]:
        question = ask(session, now, **options)  # type: ignore[arg-type]

        return {one.run_id: one.place for one in question.problem.accepted}

    assert places() == {str(run.run_id): run.place for run in plan.runs}
    assert places(in_order_of=earlier) == {str(run.run_id): run.place for run in earlier.runs}


def test_a_change_isnt_accepted_past_the_question_about_older_pieces(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = new_desk(session, monkeypatch)
    plan = plan_store.read_plan(session, desk.propose())
    assert plan is not None
    monkeypatch.setattr(accepting, "plan_of_offer", lambda *_: plan)

    class Question:
        project_id, revision_id = desk.scene.project_id, desk.scene.label_revision_id

        def model_dump(self, **_: object) -> dict[str, str]:
            return {}

    monkeypatch.setattr(pieces, "printed_before", lambda *_: [Question()])

    with pytest.raises(ConflictError) as refused:
        accepting.accept_change(session, OWNER, "seen")

    assert refused.value.code == "pieces_not_answered"
    assert printer.attempts_for_runs(session, list(desk.scene.runs.values())) == []
    assert sum(desk.reserved().values()) == 0
