"""Files that only a share knows, or that aren't in the library yet, while that share is away."""

import shutil

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.imports import watched, watched_preview
from filamentry.imports.models import ImportRecord, WatchedFile
from filamentry.imports.watched_preview import Group
from filamentry.library import models as library_models
from tests.test_imports_folder_share_support import (
    FOLDER,
    Share,
    answer,
    make_unreadable,
    missing,
    one_question,
    share,
    waiting,
)
from tests.test_imports_support import fake_reader, importer, library_notes
from tests.test_imports_watched import Folder, count, folder

__all__ = ["fake_reader", "folder", "importer", "library_notes", "share"]

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]


@pytest.fixture
def new_share(
    folder: Folder, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Share:
    """The first look is ready and nothing is accepted yet."""
    away = tmp_path_factory.mktemp("away") / "nas"
    new_share = Share(folder, away, monkeypatch)
    folder.write("keep.3mf", b"keep", shape="keep")
    folder.write("shares/nas/knob.3mf", b"knob", shape="knob")
    folder.settle()

    return new_share


def accept(session_factory: Factory, *groups: Group) -> None:
    with session_factory() as session, session.begin():
        watched_preview.accept_preview(session, groups)


def state_of_knob(session_factory: Factory) -> str:
    with session_factory() as session:
        return session.scalars(
            select(WatchedFile.state).where(WatchedFile.path == "shares/nas/knob.3mf")
        ).one()


@pytest.mark.parametrize("how", ["unmounted", "removed", "new_number"])
def test_a_left_out_file_is_still_left_out_when_its_share_is_back(
    folder: Folder, new_share: Share, session_factory: Factory, client: TestClient, how: str
) -> None:
    accept(session_factory, Group("keep", ("keep.3mf",)))
    folder.scan()
    new_share.unmount()

    if how == "removed":
        new_share.path.rmdir()

    for _ in range(4):
        folder.scan()

    assert waiting(client) == [("shares/nas", "gone" if how == "removed" else "empty")]

    if how == "removed":
        new_share.path.mkdir()

    new_share.mount()

    if how == "new_number":
        new_share.path.rename(new_share.away)
        shutil.copytree(new_share.away, new_share.path)

    folder.settle()

    assert waiting(client) == []
    assert state_of_knob(session_factory) == "proposed"
    assert count(session_factory, ImportRecord) == 1


def test_an_accepted_file_keeps_its_group_while_its_share_is_away(
    folder: Folder, new_share: Share, session_factory: Factory
) -> None:
    accept(
        session_factory,
        Group("keep", ("keep.3mf",)),
        Group("Door handle", ("shares/nas/knob.3mf",)),
    )
    new_share.unmount()

    for _ in range(4):
        folder.scan()

    assert state_of_knob(session_factory) == "accepted"

    new_share.mount()
    folder.settle()

    with session_factory() as session:
        names = set(session.scalars(select(library_models.Model.name)))

    assert state_of_knob(session_factory) == "imported"
    assert "Door handle" in names


def test_left_out_files_are_let_go_after_the_answer(
    folder: Folder, new_share: Share, session_factory: Factory, client: TestClient
) -> None:
    accept(session_factory, Group("keep", ("keep.3mf",)))
    new_share.unmount()
    folder.scan()

    assert answer(client, one_question(client), "empty").status_code == 200
    folder.settle()

    assert client.get(FOLDER).json()["proposed_files"] == 0
    assert waiting(client) == []


@pytest.mark.parametrize("how", ["empty", "gone"])
def test_a_share_with_all_the_files_of_the_folder_can_be_let_go(
    folder: Folder, share: Share, client: TestClient, how: str
) -> None:
    (folder.root / "keep.3mf").unlink()
    folder.settle()
    share.unmount()

    if how == "gone":
        share.path.rmdir()

    folder.settle()
    folder.scan()
    assert client.get(FOLDER).json()["state"] == "available"
    assert waiting(client) == [("shares/nas", how)]
    assert missing(client) == ["keep.3mf"]

    assert answer(client, one_question(client), how).status_code == 200
    assert folder.scan().available
    assert missing(client) == ["keep.3mf"]

    for _ in range(3):
        assert folder.scan().available
        assert waiting(client) == []
        assert len(missing(client)) == 3


def test_a_mount_point_that_is_removed_after_the_answer_asks_nothing(
    folder: Folder, share: Share, client: TestClient
) -> None:
    (folder.root / "keep.3mf").unlink()
    folder.settle()
    share.unmount()
    folder.scan()
    answer(client, one_question(client), "empty")
    share.path.rmdir()

    for _ in range(3):
        assert folder.scan().available
        assert waiting(client) == []

    assert len(missing(client)) == 3


def test_an_unreadable_share_with_all_the_files_is_not_the_whole_folder(
    folder: Folder, share: Share, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    (folder.root / "keep.3mf").unlink()
    folder.settle()
    make_unreadable(share, monkeypatch)
    folder.settle()

    assert client.get(FOLDER).json()["state"] == "available"
    assert waiting(client) == [("shares/nas", "unreachable")]


@pytest.mark.parametrize(
    "left_behind", [".DS_Store", "lost+found/found", "@eaDir/thumbnail.jpg", "empty/.hidden"]
)
def test_a_share_with_only_files_that_the_owner_never_put_there_is_empty(
    folder: Folder, share: Share, client: TestClient, left_behind: str
) -> None:
    shutil.rmtree(share.path / "deep")
    (share.path / "knob.3mf").unlink()
    folder.write(f"shares/nas/{left_behind}", b"not of the owner")
    folder.settle()
    folder.scan()

    assert waiting(client) == [("shares/nas", "empty")]
    assert missing(client) == []

    answer(client, one_question(client), "empty")
    folder.settle()

    assert len(missing(client)) == 2


def test_it_really_is_empty_counts_only_for_the_disk_that_was_there(
    folder: Folder, share: Share, client: TestClient
) -> None:
    share.mount_another()
    folder.scan()
    answer(client, one_question(client), "empty")
    share.mount()
    folder.scan()
    assert waiting(client) == []

    shutil.rmtree(share.path / "deep")
    (share.path / "knob.3mf").unlink()
    folder.settle()

    assert waiting(client) == [("shares/nas", "empty")]
    assert missing(client) == []


def test_a_share_that_is_swapped_during_a_check_is_not_copied(
    folder: Folder, share: Share, session_factory: Factory, client: TestClient
) -> None:
    folder.write("shares/nas/new.3mf", b"new", shape="new")
    folder.write("other.3mf", b"other", shape="other")
    folder.scan()
    imports = count(session_factory, ImportRecord)

    def swap() -> None:
        if not share.away.exists():
            share.mount_another()
            folder.write("shares/nas/new.3mf", b"foreign", shape="foreign")

    watched.scan(session_factory, folder.now.replace(minute=30), swap)
    folder.importer.run()

    # The file outside the share is copied as usual.
    assert count(session_factory, ImportRecord) == imports + 1

    folder.now = folder.now.replace(minute=31)
    folder.scan()

    assert waiting(client) == [("shares/nas", "other_disk")]
    assert count(session_factory, ImportRecord) == imports + 1
    assert missing(client) == []
