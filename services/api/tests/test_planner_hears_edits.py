"""What the planner does by itself after an edit in the library or a confirmed print: through the
listeners and the worker, as in the app."""

from collections.abc import Callable, Iterator
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.core.jobs import Job, JobStatus, run_next_job
from filamentry.library import service as library
from filamentry.library.contracts import NewRevision
from filamentry.modules import build_job_registry
from filamentry.planner import jobs
from filamentry.planner.listening import FOLLOW_JOB
from filamentry.planner.models import ProjectPartRow
from tests.test_planner_builds_support import PartsScene, enclosure_with_parts

pytestmark = pytest.mark.postgres

type Work = Callable[[], None]


@pytest.fixture
def scene(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> Iterator[PartsScene]:
    yield enclosure_with_parts(session, monkeypatch)


@pytest.fixture
def work(session: Session, session_factory: sessionmaker[Session]) -> Work:
    """Saves, and lets the worker do everything that waits."""
    registry = build_job_registry()

    def do_all() -> None:
        session.commit()

        while run_next_job(session_factory, registry):
            pass

        failed = session.scalars(select(Job.error).where(Job.status == JobStatus.FAILED)).all()
        assert failed == []
        session.expire_all()

    return do_all


def part_row(scene: PartsScene, project_id: UUID, name: str) -> ProjectPartRow:
    return scene.session.scalars(
        select(ProjectPartRow).where(
            ProjectPartRow.project_id == project_id, ProjectPartRow.part_id == scene.parts[name]
        )
    ).one()


def newest_entry(session: Session, action: str) -> UUID:
    [entry, *_], _ = activity.list_events(session, ActivityFilter(actions=(action,)), limit=1)

    return entry.id


def test_open_projects_follow_the_number_of_a_part_and_its_undo(
    scene: PartsScene, work: Work
) -> None:
    """D10, criterion 38."""
    project_id = scene.build()
    work()
    library.update_part(scene.session, OWNER, scene.parts["Drive rail"], quantity=6)
    work()
    lower = part_row(scene, project_id, "Drive rail").needed
    library.undo(scene.session, OWNER, newest_entry(scene.session, "part.updated"))
    work()

    assert lower == 6
    assert part_row(scene, project_id, "Drive rail").needed == 8


def test_an_edit_that_changes_no_number_says_nothing(scene: PartsScene, work: Work) -> None:
    scene.build()
    work()
    library.rename_part(scene.session, OWNER, scene.parts["Drive rail"], "Rail")
    scene.session.commit()
    kinds = scene.session.scalars(select(Job.kind).where(Job.status == JobStatus.QUEUED)).all()

    assert "planner.parts_edited" not in kinds


def test_open_projects_go_on_with_another_revision_in_use(scene: PartsScene, work: Work) -> None:
    project_id = scene.build()
    work()
    revision_id = library.add_revision(scene.session, OWNER, NewRevision(scene.parts["Frame"], "2"))
    library.set_preferred(scene.session, OWNER, revision_id, True)
    work()

    assert part_row(scene, project_id, "Frame").revision_id == revision_id


def test_the_last_good_plate_finishes_the_project_without_a_plan(
    scene: PartsScene, work: Work
) -> None:
    project_id = scene.build()
    scene.seven_plates_good(project_id)

    for hour, number in enumerate(("07", "08", "06", "09")):
        scene.print_plate(number, project_id, started=f"2026-01-15 {hour + 10:02}:00")

    work()

    assert scene.project(project_id).state == "finished"


def test_the_round_of_every_minute_adds_no_jobs(
    scene: PartsScene, work: Work, session_factory: sessionmaker[Session]
) -> None:
    scene.build()
    work()
    count = select(func.count()).select_from(Job).where(Job.kind == FOLLOW_JOB)
    before = scene.session.scalar(count)

    for _ in range(3):
        jobs.follow_every_minute(session_factory)

    assert scene.session.scalar(count) == before
