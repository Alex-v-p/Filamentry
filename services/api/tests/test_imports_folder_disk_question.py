"""Yes to "another disk" only ever confirms the disk that was asked about (D3, criterion 62)."""

import os
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.imports import folder_reading, views, watched, watched_preview
from filamentry.imports.models import WatchedFolder
from filamentry.imports.watched_disk import FolderState
from tests.test_imports_history_files import entries
from tests.test_imports_support import fake_reader, importer, library_notes
from tests.test_imports_watched import WATCHED, Folder, folder

__all__ = ["fake_reader", "folder", "importer", "library_notes"]

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]


def the_known_disk_is_back(folder: Folder, session_factory: Factory) -> str:
    """The folder asks about another disk, and then the disk it knows is there again."""
    known = folder.write("known.3mf", b"known", shape="known")
    folder.write("keep.3mf", b"keep", shape="keep")
    folder.settle()
    folder.accept_all()
    # Seen once, so the check of the returned disk has a file to copy.
    folder.write("new.3mf", b"new", shape="new")
    folder.scan()
    # The other disk doesn't have one of the known files.
    aside = known.with_suffix(".aside")
    known.rename(aside)
    folder.change_disk()
    folder.scan()
    aside.rename(known)
    identity = folder_reading.identity_of(folder.root)
    assert identity is not None

    with session_factory() as session, session.begin():
        row = session.get_one(WatchedFolder, 1)
        assert row.state == FolderState.OTHER_DISK
        row.root_identity = identity

    return identity


def open_question(session_factory: Factory) -> UUID:
    with session_factory() as session:
        question_id = views.watched_status(session).disk_question_id

    assert question_id is not None

    return question_id


def stored_identity(session_factory: Factory) -> str | None:
    with session_factory() as session:
        return session.get_one(WatchedFolder, 1).root_identity


def test_yes_while_the_returned_disk_is_checked_confirms_nothing(
    folder: Folder, session_factory: Factory
) -> None:
    identity = the_known_disk_is_back(folder, session_factory)
    question_id = open_question(session_factory)
    states: list[str] = []

    def press() -> None:
        with (
            pytest.raises(ConflictError),
            session_factory() as session,
            session.begin(),
        ):
            watched_preview.answer_disk_question(session, OWNER, question_id)

        with session_factory() as session:
            states.append(session.get_one(WatchedFolder, 1).state)

    folder.now += watched.STABLE_AFTER
    watched.scan(session_factory, folder.now, between_files=press)

    assert states and set(states) == {FolderState.CHECKING}
    assert stored_identity(session_factory) == identity

    with session_factory() as session:
        assert entries(session, "folder.trusted") == []


class Slot:
    """Where disks are swapped: 0 is the known one, any other number another disk."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.disk = 0
        statvfs = os.statvfs
        monkeypatch.setattr(
            os,
            "statvfs",
            lambda path: SimpleNamespace(f_fsid=statvfs(path).f_fsid + self.disk),
        )


@pytest.fixture
def asked_about_disk_1(folder: Folder, monkeypatch: pytest.MonkeyPatch) -> Slot:
    """One of the two known files isn't on the other disk, so Filamentry asks."""
    slot = Slot(monkeypatch)
    folder.write("keep.3mf", b"keep", shape="keep")
    folder.write("known.3mf", b"known", shape="known")
    folder.settle()
    folder.accept_all()

    (folder.root / "known.3mf").unlink()
    slot.disk = 1
    folder.scan()

    return slot


# Straight to a third disk, and by way of the known one.
@pytest.mark.parametrize("next_disks", [(2,), (0, 2), (0,)])
def test_yes_on_an_old_page_confirms_no_other_disk(
    folder: Folder,
    asked_about_disk_1: Slot,
    session_factory: Factory,
    client: TestClient,
    next_disks: tuple[int, ...],
) -> None:
    page = client.get(WATCHED).json()

    for disk in next_disks:
        asked_about_disk_1.disk = disk
        folder.scan()

    before = client.get(WATCHED).json()
    known = stored_identity(session_factory)
    answer = client.post(
        f"{WATCHED}/trust-root", json={"disk_question_id": page["disk_question_id"]}
    )

    assert answer.status_code == 409
    assert client.get(WATCHED).json() == before
    assert before["disk_question_id"] != page["disk_question_id"]
    assert stored_identity(session_factory) == known

    with session_factory() as session:
        assert entries(session, "folder.trusted") == []


def test_the_question_stays_the_same_while_the_disk_does(
    folder: Folder, asked_about_disk_1: Slot, session_factory: Factory, client: TestClient
) -> None:
    question_id = client.get(WATCHED).json()["disk_question_id"]
    folder.settle()
    # The page shows an ID that says nothing about the disk itself.
    assert UUID(question_id) == open_question(session_factory)

    answer = client.post(f"{WATCHED}/trust-root", json={"disk_question_id": question_id})

    assert (answer.json()["state"], answer.json()["disk_question_id"]) == ("checking", None)
    assert stored_identity(session_factory) == folder_reading.identity_of(folder.root)


def test_without_a_question_there_is_nothing_to_confirm(
    folder: Folder, session_factory: Factory, client: TestClient
) -> None:
    folder.write("keep.3mf", b"keep")
    folder.settle()
    answer = client.post(f"{WATCHED}/trust-root", json={"disk_question_id": str(uuid4())})

    assert answer.status_code == 409
    assert client.get(WATCHED).json()["state"] == "available"

    with session_factory() as session:
        assert entries(session, "folder.trusted") == []
