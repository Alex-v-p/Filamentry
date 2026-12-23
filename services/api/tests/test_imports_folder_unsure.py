"""Cases where Filamentry can't be sure what became of a file in the watched folder.

It then follows nothing, and the owner chooses (D3, criterion 61).
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.imports import watched
from filamentry.imports.folder_reading import Listing, read_root
from filamentry.imports.models import ImportRecord, WatchedFile
from filamentry.imports.watched_states import FileState
from filamentry.library import models as library_models
from tests.test_imports_folder_moves import (
    MISSING,
    copy_to,
    knob,
    missing,
    missing_item,
    row_of,
    second_file_with_the_same_bytes,
)
from tests.test_imports_support import LibraryNotes, fake_reader, importer, library_notes
from tests.test_imports_watched import Folder, folder

__all__ = ["fake_reader", "folder", "importer", "knob", "library_notes"]

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]


def make_unreadable(monkeypatch: pytest.MonkeyPatch, *places: str) -> None:
    """As if these subfolders, given with a "/" at the end, can't be opened."""

    def with_gaps(root: Path) -> Listing | None:
        listing = read_root(root)
        assert listing is not None
        listing.unreadable.extend(places)

        for path in list(listing.files):
            if path.startswith(places):
                del listing.files[path]

        return listing

    monkeypatch.setattr(watched, "read_root", with_gaps)


@pytest.mark.parametrize(
    ("last_save", "state"),
    [(b"knob", FileState.OBSERVED), (b"", FileState.SKIPPED)],
)
def test_a_gone_file_that_was_changed_just_before_counts(
    folder: Folder,
    knob: Path,
    session_factory: Factory,
    client: TestClient,
    last_save: bytes,
    state: FileState,
) -> None:
    second = second_file_with_the_same_bytes(folder)
    folder.write("second.stl", last_save, shape="knob")
    folder.scan()

    if state == FileState.SKIPPED:
        folder.scan()

    second.unlink()
    folder.settle()
    assert row_of(session_factory, "second.stl").state == state

    knob.unlink()
    copy_to(folder, "old/knob.stl")
    folder.settle()

    assert missing(client) == {"knob.stl": ["old/knob.stl"], "second.stl": ["old/knob.stl"]}


def test_a_second_new_place_may_be_where_nothing_can_be_read(
    folder: Folder, knob: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    (folder.root / "locked").mkdir()
    knob.rename(folder.root / "locked" / "knob.stl")
    make_unreadable(monkeypatch, "locked/")
    copy_to(folder, "a/knob.stl")
    folder.settle()

    assert missing(client) == {"knob.stl": ["a/knob.stl"]}


def test_a_file_that_was_away_once_may_be_back_where_nothing_can_be_read(
    folder: Folder,
    session_factory: Factory,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = copy_to(folder, "sub/knob.stl")
    folder.write("keep.3mf", b"keep", shape="keep")
    folder.settle()
    folder.accept_all()

    content = original.read_bytes()
    original.unlink()
    copy_to(folder, "a/knob.stl")
    folder.scan()
    original.write_bytes(content)
    make_unreadable(monkeypatch, "sub/")
    folder.scan()

    assert row_of(session_factory, "sub/knob.stl").state == FileState.IMPORTED
    assert row_of(session_factory, "a/knob.stl").state == FileState.DUPLICATE
    assert missing(client) == {}


@pytest.mark.parametrize("is_answered_first", [True, False])
def test_a_file_moved_over_one_that_waits_for_an_answer_keeps_its_own_model(
    folder: Folder,
    knob: Path,
    session_factory: Factory,
    client: TestClient,
    is_answered_first: bool,
) -> None:
    twin = folder.write("twin.stl", b"twin", shape="knob")
    folder.settle()
    before = row_of(session_factory, "knob.stl")
    assert row_of(session_factory, "twin.stl").model_file_id is None

    knob.rename(twin)
    folder.settle()
    folder.scan()
    assert missing(client) == {"knob.stl": ["twin.stl"]}

    if is_answered_first:
        answer_waiting_import(session_factory, client)

    item = missing_item(client, "knob.stl")
    place = {"place_id": item["places"][0]["id"]}
    assert client.post(f"{MISSING}/{item['id']}/use-place", json=place).status_code == 204

    if not is_answered_first:
        answer_waiting_import(session_factory, client)

    after = row_of(session_factory, "twin.stl")
    assert (after.model_id, after.model_file_id) == (before.model_id, before.model_file_id)


def answer_waiting_import(session_factory: Factory, client: TestClient) -> None:
    with session_factory() as session:
        record = session.scalars(
            select(ImportRecord).where(ImportRecord.file_name == "twin.stl")
        ).one()

    answer = client.post(
        f"/api/v1/imports/records/{record.id}/belongs-to",
        json={"version": record.version, "new_model_name": "Twin"},
    )
    assert answer.status_code == 200, answer.text

    with session_factory() as session:
        models = session.scalars(select(library_models.Model.name)).all()

    assert "Twin" in models


def test_a_place_is_not_used_while_the_folder_is_on_another_disk(
    folder: Folder, knob: Path, session_factory: Factory, client: TestClient
) -> None:
    keep = folder.root / "keep.3mf"
    knob.unlink()
    copy_to(folder, "a/knob.stl")
    copy_to(folder, "b/knob.stl")
    folder.settle()
    item = missing_item(client, "knob.stl")
    keep.unlink()
    folder.change_disk()
    folder.scan()

    place = {"place_id": item["places"][0]["id"]}
    refused = client.post(f"{MISSING}/{item['id']}/use-place", json=place)

    assert refused.status_code == 409
    assert row_of(session_factory, "a/knob.stl").state == FileState.DUPLICATE
    # Forgetting says nothing about what is in the folder.
    assert client.post(f"{MISSING}/{item['id']}/forget").status_code == 204


def test_a_scan_does_nothing_while_another_one_is_busy(
    folder: Folder, knob: Path, session_factory: Factory, library_notes: LibraryNotes
) -> None:
    """Otherwise one short absence would be counted by both."""
    folder.write("new.3mf", b"new", shape="new")
    folder.scan()
    content = knob.read_bytes()
    knob.unlink()
    runs: list[bool] = []

    def scan_meanwhile() -> None:
        runs.append(watched.scan(session_factory, folder.now).did_run)

    folder.now += watched.STABLE_AFTER
    outer = watched.scan(session_factory, folder.now, between_files=scan_meanwhile)
    knob.write_bytes(content)

    assert outer.did_run
    assert runs == [False]
    assert library_notes.missing == {}

    with session_factory() as session:
        absences = session.scalar(
            select(WatchedFile.absent_scans).where(WatchedFile.path == "knob.stl")
        )

    assert absences == 1
    # The lock is free again.
    assert folder.scan().did_run
