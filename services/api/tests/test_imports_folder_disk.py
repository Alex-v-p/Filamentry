"""The watched folder is on another disk than at the last good check (D3, criterion 62)."""

import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.imports import folder_reading, watched, watched_files
from filamentry.imports.folder_reading import Listing, read_root
from filamentry.imports.models import WatchedFile, WatchedFolder
from filamentry.imports.watched_disk import FolderState
from filamentry.library import models as library_models
from tests.test_activity_sentences_support import the_entry
from tests.test_imports_history_files import entries
from tests.test_imports_support import LibraryNotes, fake_reader, importer, library_notes
from tests.test_imports_watched import Folder, count, folder

__all__ = ["fake_reader", "folder", "importer", "library_notes"]

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]

FOLDER = "/api/v1/imports/watched"


def with_files(folder: Folder, number: int) -> list[Path]:
    paths = [
        folder.write(f"model-{index}.3mf", f"content {index}".encode(), shape=f"shape {index}")
        for index in range(number)
    ]
    folder.settle()
    folder.accept_all()

    return paths


def stored_rows(session_factory: Factory) -> list[dict[str, Any]]:
    """Everything that is remembered about files, to see that nothing at all changed."""
    with session_factory() as session:
        rows = session.scalars(select(WatchedFile).order_by(WatchedFile.path))

        return [
            {column.name: getattr(row, column.name) for column in WatchedFile.__table__.columns}
            for row in rows
        ]


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The files in the folder that were opened."""
    paths: list[str] = []
    open_inside = folder_reading.open_inside

    def noted(root: Path, relative: str) -> Any:
        paths.append(relative)

        return open_inside(root, relative)

    monkeypatch.setattr(folder_reading, "open_inside", noted)
    monkeypatch.setattr(watched_files, "open_inside", noted)

    return paths


def test_another_device_number_with_the_same_files_asks_nothing(
    folder: Folder, session_factory: Factory
) -> None:
    """I419: Btrfs and network shares can get another ``st_dev`` after a restart."""
    with_files(folder, 3)
    status = folder.root.stat()

    with session_factory() as session:
        identity = session.get_one(WatchedFolder, 1).root_identity

    assert identity == folder_reading.identity_of(folder.root)
    assert str(identity).startswith(f"{status.st_dev}:{status.st_ino}:")

    folder.change_disk()
    folder.write("new.3mf", b"beside them", shape="new")

    assert folder.scan().available

    with session_factory() as session:
        assert session.get_one(WatchedFolder, 1).root_identity == identity
        assert entries(session, "folder.trusted", "folder.unavailable", "folder.available") == []

    # The check just went on, so the new file is taken in as usual.
    folder.scan()
    assert count(session_factory, library_models.Model) == 4


def test_another_disk_with_the_same_numbers_is_another_disk(
    folder: Folder, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second ext4 disk in the same slot has the same ``st_dev`` and ``st_ino``."""
    path = with_files(folder, 2)[0]
    path.write_bytes(b"what the other disk has at this path")
    before = stored_rows(session_factory)
    statvfs = os.statvfs

    def of_the_other_disk(root: Path) -> SimpleNamespace:
        return SimpleNamespace(f_fsid=statvfs(root).f_fsid + 1)

    monkeypatch.setattr(os, "statvfs", of_the_other_disk)

    assert not folder.settle().available
    assert stored_rows(session_factory) == before

    with session_factory() as session:
        assert session.get_one(WatchedFolder, 1).state == FolderState.OTHER_DISK


def test_a_disk_that_is_changed_while_it_is_listed_changes_nothing(
    folder: Folder, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    with_files(folder, 2)[0].unlink()
    before = stored_rows(session_factory)
    identity = folder_reading.identity_of(folder.root)
    seen = iter([identity, "0:0:0"])
    monkeypatch.setattr(folder_reading, "identity_of", lambda _: next(seen))

    assert not folder.scan().available
    assert stored_rows(session_factory) == before


def test_the_repair_folder_of_a_disk_is_not_a_gap_in_the_list(folder: Folder) -> None:
    """Its owner is root, so on an ext4 disk no list would ever be complete."""
    folder.write("lost+found/knob.stl", b"knob")
    listing = read_root(folder.root)

    assert listing is not None
    assert listing.files == {}


def test_a_known_file_that_is_gone_waits_for_the_answer(
    folder: Folder,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
    opened: list[str],
) -> None:
    paths = with_files(folder, 21)
    paths[7].unlink()
    folder.write("new.3mf", b"beside them", shape="new")
    folder.change_disk()
    before = stored_rows(session_factory)
    opened.clear()

    for _ in range(10):
        assert not folder.scan().available

    status = client.get(FOLDER).json()
    assert (status["state"], status["name"]) == ("other_disk", folder.root.name)
    # Since the first of these checks, and with the last good one from before them.
    assert status["last_successful_scan_at"] < status["state_since"] < status["last_scan_at"]
    assert stored_rows(session_factory) == before
    assert opened == []
    assert library_notes.missing == {}

    answer = folder.confirm_disk(client)
    assert answer.json()["state"] == "checking"
    assert stored_rows(session_factory) == before

    folder.settle()

    assert client.get(FOLDER).json()["missing_files"] == ["model-7.3mf"]
    assert client.get(FOLDER).json()["state"] == "available"
    assert list(library_notes.missing.values()) == [True]
    assert count(session_factory, library_models.Model) == 22

    with session_factory() as session:
        the_entry(session, "folder.trusted")
        # The folder could be read all the time.
        assert entries(session, "folder.unavailable", "folder.available") == []


@pytest.mark.parametrize("difference", ["size", "time"])
def test_a_known_file_that_is_different_asks(folder: Folder, difference: str) -> None:
    path = with_files(folder, 2)[0]

    if difference == "size":
        status = path.stat()
        path.write_bytes(b"longer than it was")
        os.utime(path, ns=(status.st_atime_ns, status.st_mtime_ns))
    else:
        os.utime(path, ns=(1, 1))

    folder.change_disk()

    assert not folder.scan().available


def test_with_nothing_added_yet_it_asks(folder: Folder, session_factory: Factory) -> None:
    folder.write("a.3mf", b"a")
    folder.settle()
    folder.change_disk()
    folder.write("b.3mf", b"b", shape="b")
    before = stored_rows(session_factory)

    folder.settle()

    assert stored_rows(session_factory) == before

    with session_factory() as session:
        assert session.get_one(WatchedFolder, 1).state == FolderState.OTHER_DISK


@pytest.mark.parametrize("is_empty", [True, False])
def test_with_every_known_file_missing_it_asks(
    folder: Folder, session_factory: Factory, is_empty: bool
) -> None:
    path = with_files(folder, 1)[0]
    other = folder.write("other.txt.gcode", b"other", shape="other")
    folder.scan()
    path.unlink()
    folder.settle()
    other.unlink()

    if not is_empty:
        folder.write("unknown.3mf", b"unknown", shape="unknown")

    # "other" was added too, and is gone together with the rest.
    with session_factory() as session, session.begin():
        for row in session.scalars(select(WatchedFile)):
            row.missing_since = row.missing_since or folder.now

    folder.change_disk()
    before = stored_rows(session_factory)
    folder.settle()

    assert stored_rows(session_factory) == before

    with session_factory() as session:
        assert session.get_one(WatchedFolder, 1).state == FolderState.OTHER_DISK


def test_a_list_that_is_not_complete_asks(folder: Folder, monkeypatch: pytest.MonkeyPatch) -> None:
    with_files(folder, 1)
    folder.change_disk()

    def with_a_gap(root: Path) -> Listing | None:
        listing = read_root(root)
        assert listing is not None
        listing.unreadable.append("locked/")

        return listing

    monkeypatch.setattr(watched, "read_root", with_a_gap)
    assert not folder.scan().available

    # "Try again": everything can be read now, so there is nothing left to ask.
    monkeypatch.setattr(watched, "read_root", read_root)
    assert folder.scan().available


def test_the_answer_is_about_the_disk_that_was_seen(
    folder: Folder, session_factory: Factory, client: TestClient
) -> None:
    with_files(folder, 2)[0].unlink()
    folder.change_disk()
    folder.scan()
    folder.confirm_disk(client)
    # Yet another disk is there before the check starts.
    folder.change_disk()

    assert not folder.scan().available

    with session_factory() as session:
        assert session.get_one(WatchedFolder, 1).state == FolderState.OTHER_DISK


def test_a_lost_folder_that_returns_on_another_disk_is_reached_once(
    folder: Folder, session_factory: Factory, client: TestClient
) -> None:
    path, other = with_files(folder, 2)
    content = other.read_bytes()
    path.unlink()
    other.unlink()
    folder.settle()
    other.write_bytes(content)
    folder.change_disk()
    folder.scan()
    other.unlink()
    folder.scan()
    other.write_bytes(content)
    folder.scan()
    folder.confirm_disk(client)
    folder.settle()

    with session_factory() as session:
        the_entry(session, "folder.unavailable")
        the_entry(session, "folder.available")


def test_a_disk_that_is_changed_during_a_check_ends_it(
    folder: Folder,
    session_factory: Factory,
    monkeypatch: pytest.MonkeyPatch,
    library_notes: LibraryNotes,
    opened: list[str],
) -> None:
    with_files(folder, 2)[0].unlink()
    folder.write("new.3mf", b"new", shape="new")
    folder.scan()
    opened.clear()
    monkeypatch.setattr(watched, "identity_of", lambda _: "0:0:0")

    assert not folder.scan().available
    assert opened == []
    assert library_notes.missing == {}
    assert count(session_factory, library_models.Model) == 2


def test_an_empty_folder_is_out_of_reach_when_only_a_copy_was_left(
    folder: Folder, client: TestClient, library_notes: LibraryNotes
) -> None:
    """F21, for a folder whose one file went back to the bytes of an earlier revision."""
    [path] = with_files(folder, 1)
    earlier = path.read_bytes()
    folder.write(path.name, b"saved again", shape="shape 0")
    folder.settle()
    path.write_bytes(earlier)
    folder.settle()
    assert client.get(FOLDER).json()["duplicate_files"] == [path.name]
    before = dict(library_notes.missing)

    path.unlink()

    for _ in range(3):
        assert not folder.scan().available

    assert library_notes.missing == before
