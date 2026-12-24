"""What a check counts and tells: absences, files that wait for an answer, stops and moves."""

from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.activity.models import ActivityRecord
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import JobReleased
from filamentry.imports import (
    decisions,
    folder_reading,
    open_questions,
    watched,
    watched_moves,
)
from filamentry.imports.models import ImportRecord
from filamentry.imports.watched_states import FileState
from tests.test_imports_folder_moves import missing, row_of
from tests.test_imports_folder_unsure import answer_waiting_import, make_unreadable
from tests.test_imports_support import fake_reader, importer, library_notes
from tests.test_imports_watched import Folder, folder
from tests.test_library_parts import wait_until_blocked

__all__ = ["fake_reader", "folder", "importer", "library_notes"]

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]


def add(folder: Folder, *names: str) -> None:
    for name in names:
        folder.write(name, name.encode(), shape=name)

    folder.settle()
    folder.accept_all()


def waiting_file(folder: Folder) -> None:
    """``twin.stl`` has the shape of ``knob.stl``, so its import asks which model it is."""
    folder.write("knob.stl", b"knob", shape="knob")
    folder.write("keep.3mf", b"keep", shape="keep")
    folder.settle()
    folder.accept_all()
    folder.write("twin.stl", b"twin", shape="knob")
    folder.settle()


@pytest.mark.parametrize("checks_away", [1, 2])
def test_a_waiting_file_that_was_away_is_still_followed(
    folder: Folder, session_factory: Factory, client: TestClient, checks_away: int
) -> None:
    waiting_file(folder)
    (folder.root / "twin.stl").unlink()

    for _ in range(checks_away):
        folder.scan()

    folder.write("sorted/twin.stl", b"twin", shape="knob")
    folder.settle()
    answer_waiting_import(session_factory, client)
    folder.scan()

    assert row_of(session_factory, "sorted/twin.stl").model_file_id is not None
    assert missing(client) == {}


def test_a_waiting_file_that_stays_away_is_asked_about(
    folder: Folder, session_factory: Factory, client: TestClient
) -> None:
    waiting_file(folder)
    (folder.root / "twin.stl").unlink()
    folder.settle()
    folder.scan()
    answer_waiting_import(session_factory, client)
    folder.scan()

    assert missing(client) == {"twin.stl": []}


def test_a_gone_waiting_file_is_no_reason_to_ask_about_the_disk(
    folder: Folder, client: TestClient
) -> None:
    waiting_file(folder)
    (folder.root / "twin.stl").unlink()
    folder.settle()
    folder.change_disk()

    assert folder.scan().available


@pytest.mark.parametrize("is_answered_before_the_check", [True, False])
def test_an_answer_during_the_check_keeps_the_file(
    folder: Folder,
    session_factory: Factory,
    client: TestClient,
    is_answered_before_the_check: bool,
) -> None:
    """The check would drop the gone file at the moment that its import gets a place."""
    waiting_file(folder)
    (folder.root / "twin.stl").unlink()
    folder.settle()

    with session_factory() as session:
        waiting = session.scalars(
            select(ImportRecord).where(ImportRecord.file_name == "twin.stl")
        ).one()

    def answer(session: Session) -> None:
        decisions.choose_owner_of_file(
            session, OWNER, waiting.id, waiting.version, new_model_name="Twin"
        )
        session.flush()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(session_factory) as answering:
            if is_answered_before_the_check:
                answer(answering)
            else:
                # What an answer locks first.
                decisions.load_record(answering, waiting.id)

            check = pool.submit(watched.scan, session_factory, folder.now + watched.STABLE_AFTER)
            wait_until_blocked(session_factory)

            if not is_answered_before_the_check:
                answer(answering)

        check.result(timeout=30)

    assert row_of(session_factory, "twin.stl").model_file_id is not None

    folder.settle()

    assert missing(client) == {"twin.stl": []}


def test_an_answer_about_an_unread_file_does_not_collide_with_a_move(
    folder: Folder, session_factory: Factory
) -> None:
    """The check reads that file to see whether it is a copy of the moved one."""
    waiting_file(folder)
    folder.write("other.stl", b"other", shape="knob")
    folder.settle()

    with session_factory() as session:
        other = session.scalars(
            select(ImportRecord).where(ImportRecord.file_name == "other.stl")
        ).one()

    (folder.root / "twin.stl").rename(folder.root / "renamed.stl")
    folder.scan()
    # Saved just now, with the size of the moved file, so the next check doesn't take it in yet.
    folder.write("other.stl", b"Twin", shape="knob")

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(session_factory) as answering:
            # What an answer locks first: every open question without a model.
            open_questions.lock_questions(answering, None)
            check = pool.submit(watched.scan, session_factory, folder.now + watched.STABLE_AFTER)
            wait_until_blocked(session_factory)
            decisions.choose_owner_of_file(
                answering, OWNER, other.id, other.version, new_model_name="Other"
            )

        check.result(timeout=30)

    assert row_of(session_factory, "renamed.stl").state == FileState.IMPORTED


def stop_a_check(folder: Folder, session_factory: Factory) -> None:
    """A check that is stopped by the worker before it copies its first file."""

    def stop() -> None:
        raise JobReleased

    folder.now += watched.STABLE_AFTER

    with pytest.raises(JobReleased):
        watched.scan(session_factory, folder.now, between_files=stop)


def test_a_check_that_stops_halfway_counts_no_absence(
    folder: Folder, session_factory: Factory, client: TestClient
) -> None:
    add(folder, "knob.stl", "keep.3mf")
    # A check only stops between files, so there has to be one to copy.
    folder.write("new.3mf", b"new", shape="new")
    folder.scan()
    (folder.root / "knob.stl").unlink()
    stop_a_check(folder, session_factory)
    stop_a_check(folder, session_factory)
    folder.scan()

    assert missing(client) == {}

    folder.scan()

    assert list(missing(client)) == ["knob.stl"]


def test_a_file_that_may_be_in_an_unreadable_part_is_not_missing(
    folder: Folder, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    add(folder, "part/knob.stl", "keep.3mf")
    (folder.root / "part" / "knob.stl").unlink()
    folder.scan()
    make_unreadable(monkeypatch, "part/")
    folder.settle()

    assert missing(client) == {}


def files_told_as_found(session_factory: Factory) -> int:
    with session_factory() as session:
        entries = session.scalars(
            select(ActivityRecord).where(ActivityRecord.action == "scan.completed")
        )

        return sum(entry.facts["files"] for entry in entries)


def test_files_taken_in_before_a_kill_are_told_by_the_next_check(
    folder: Folder, session_factory: Factory
) -> None:
    add(folder, "keep.3mf")
    told_before = files_told_as_found(session_factory)

    for name in ("a", "b", "c"):
        folder.write(f"{name}.3mf", name.encode(), shape=name)

    folder.scan()
    started = 0

    def kill_at_the_third() -> None:
        nonlocal started
        started += 1

        # Not a stop the worker can prepare for.
        if started == 3:
            raise KeyboardInterrupt

    folder.now += watched.STABLE_AFTER

    with pytest.raises(KeyboardInterrupt):
        watched.scan(session_factory, folder.now, between_files=kill_at_the_third)

    folder.settle()
    folder.settle()

    assert files_told_as_found(session_factory) == told_before + 3


def test_moved_files_of_one_size_are_read_once_each(
    folder: Folder, monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    names = [f"model-{number}.stl" for number in range(6)]
    add(folder, *names)
    reads: list[str] = []
    content_hash = folder_reading.content_hash

    def noted(*arguments: Any) -> str:
        reads.append(arguments[1])

        return content_hash(*arguments)

    monkeypatch.setattr(watched_moves, "content_hash", noted)

    for name in names:
        (folder.root / "moved").mkdir(exist_ok=True)
        (folder.root / name).rename(folder.root / "moved" / name)

    folder.settle()
    folder.scan()

    assert missing(client) == {}
    assert len(reads) <= len(names)


def test_an_import_of_a_followed_file_moves_with_it(
    folder: Folder, session_factory: Factory
) -> None:
    add(folder, "knob.stl", "keep.3mf")
    (folder.root / "knob.stl").rename(folder.root / "renamed.stl")
    folder.settle()
    folder.scan()
    model_file_id: UUID | None = row_of(session_factory, "renamed.stl").model_file_id

    with session_factory() as session:
        paths = session.scalars(
            select(ImportRecord.watched_path).where(ImportRecord.model_file_id == model_file_id)
        ).all()

    assert paths == ["renamed.stl"]
