"""Moved, copied and missing files in the watched folder (D3, criterion 61)."""

from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import UndoAvailability
from filamentry.imports.models import ImportRecord, WatchedFile
from filamentry.imports.watched_states import FileState
from filamentry.library import models as library_models
from tests.test_activity_sentences_support import check_entry, the_entry
from tests.test_imports_history_files import entries
from tests.test_imports_support import LibraryNotes, fake_reader, importer, library_notes
from tests.test_imports_watched import Folder, count, folder

__all__ = ["fake_reader", "folder", "importer", "library_notes"]

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]

MISSING = "/api/v1/imports/watched/missing"


@pytest.fixture
def knob(folder: Folder) -> Path:
    """One added file, beside another so that the folder is never empty."""
    path = folder.write("knob.stl", b"knob", shape="knob")
    folder.write("keep.3mf", b"keep", shape="keep")
    folder.settle()
    folder.accept_all()

    return path


def copy_to(folder: Folder, name: str) -> Path:
    return folder.write(name, b"knob", shape="knob")


def row_of(session_factory: Factory, path: str) -> WatchedFile:
    in_place = select(WatchedFile).where(~WatchedFile.is_displaced)

    with session_factory() as session:
        return session.scalars(in_place.where(WatchedFile.path == path)).one()


def missing(client: TestClient) -> dict[str, list[str]]:
    """Per missing file the places that are offered."""
    page = client.get(MISSING).json()
    assert page["total"] == len(page["items"])

    return {item["path"]: [place["path"] for place in item["places"]] for item in page["items"]}


def missing_item(client: TestClient, path: str) -> Any:
    return next(item for item in client.get(MISSING).json()["items"] if item["path"] == path)


def second_file_with_the_same_bytes(folder: Folder) -> Path:
    """Two library files that were last seen with the bytes of the knob.

    A check doesn't make such a pair (known bytes make no import), so what was last seen of the
    second file is set here.
    """
    path = folder.write("second.stl", b"other content", shape="second")
    folder.settle()
    folder.scan()

    with folder.importer.session_factory() as session, session.begin():
        rows = {row.path: row for row in session.scalars(select(WatchedFile))}
        assert rows["second.stl"].model_file_id is not None
        rows["second.stl"].sha256 = rows["knob.stl"].sha256

    return path


@pytest.mark.parametrize("is_listed_as_missing", [False, True])
def test_the_only_gone_file_is_followed_to_the_only_new_one(
    folder: Folder,
    knob: Path,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
    is_listed_as_missing: bool,
) -> None:
    before = row_of(session_factory, "knob.stl")
    knob.unlink()

    if is_listed_as_missing:
        folder.settle()
        assert missing(client) == {"knob.stl": []}

    copy_to(folder, "old/knob.stl")
    folder.settle()
    folder.scan()

    after = row_of(session_factory, "old/knob.stl")
    assert (after.model_id, after.model_file_id) == (before.model_id, before.model_file_id)
    assert missing(client) == {}
    assert not any(library_notes.missing.values())
    assert count(session_factory, library_models.Model) == 2

    assert before.model_id is not None
    assert before.model_file_id is not None

    with session_factory() as session:
        [found] = entries(session, "file.moved", "file.returned", "file.place_set")

    under = "knob.stl to old/knob.stl"
    check_entry(
        found,
        reads="Found **knob.stl** in a new place",
        under=under,
        linked={before.model_id, before.model_file_id},
        own={before.model_id: ("Filamentry found **knob.stl** in a new place", under)},
    )


@pytest.mark.parametrize("second_arrives", ["together", "one check later"])
def test_two_new_places_are_not_chosen_between(
    folder: Folder,
    knob: Path,
    session_factory: Factory,
    client: TestClient,
    second_arrives: str,
) -> None:
    knob.unlink()
    copy_to(folder, "a/knob.stl")

    if second_arrives == "one check later":
        # Seen for the first time in the check that takes the first copy.
        folder.scan()

    copy_to(folder, "b/knob.stl")
    folder.settle()
    folder.scan()

    assert missing(client) == {"knob.stl": ["a/knob.stl", "b/knob.stl"]}
    assert count(session_factory, library_models.Model) == 2

    with session_factory() as session:
        assert entries(session, "file.moved") == []


def test_a_copy_that_was_already_there_counts(
    folder: Folder, knob: Path, session_factory: Factory, client: TestClient
) -> None:
    copy_to(folder, "copy.stl")
    folder.settle()
    knob.unlink()
    copy_to(folder, "old/knob.stl")
    folder.settle()

    assert missing(client) == {"knob.stl": ["copy.stl", "old/knob.stl"]}


def test_a_copy_that_was_left_out_of_the_first_look_counts(
    folder: Folder, session_factory: Factory, client: TestClient
) -> None:
    knob = copy_to(folder, "knob.stl")
    copy_to(folder, "left-out.stl")
    folder.write("keep.3mf", b"keep", shape="keep")
    folder.settle()
    client.post(
        "/api/v1/imports/watched/preview/accept",
        json={"groups": [{"name": "Knob", "paths": ["knob.stl", "keep.3mf"]}]},
    )
    folder.scan()
    assert row_of(session_factory, "left-out.stl").state == FileState.PROPOSED

    knob.unlink()
    copy_to(folder, "old/knob.stl")
    folder.settle()

    assert missing(client) == {"knob.stl": ["left-out.stl", "old/knob.stl"]}


def test_a_gone_copy_is_not_the_file_itself(
    folder: Folder, knob: Path, session_factory: Factory, client: TestClient
) -> None:
    copy = copy_to(folder, "copy.stl")
    folder.settle()
    copy.unlink()
    copy_to(folder, "old/copy.stl")
    folder.settle()

    assert missing(client) == {}
    assert row_of(session_factory, "knob.stl").state == FileState.IMPORTED
    assert row_of(session_factory, "old/copy.stl").state == FileState.DUPLICATE


def test_two_missing_files_share_one_place_until_one_uses_it(
    folder: Folder, knob: Path, session_factory: Factory, client: TestClient
) -> None:
    second = second_file_with_the_same_bytes(folder)
    knob.unlink()
    second.unlink()
    copy_to(folder, "new.stl")
    folder.settle()

    assert missing(client) == {"knob.stl": ["new.stl"], "second.stl": ["new.stl"]}

    item = missing_item(client, "knob.stl")
    place = {"place_id": item["places"][0]["id"]}
    other = missing_item(client, "second.stl")

    assert client.post(f"{MISSING}/{item['id']}/use-place", json=place).status_code == 204
    assert missing(client) == {"second.stl": []}

    refused = client.post(f"{MISSING}/{other['id']}/use-place", json=place)
    assert refused.status_code == 409
    assert str(row_of(session_factory, "new.stl").model_id) == item["model_id"]

    folder.scan()
    assert missing(client) == {"second.stl": []}

    with session_factory() as session:
        chosen = the_entry(session, "file.place_set")
        assert entries(session, "file.moved", "file.returned") == []

    under = "knob.stl to new.stl"
    check_entry(
        chosen,
        reads="Set a new place for **new.stl**",
        under=under,
        own={UUID(item["model_id"]): ("You set a new place for **new.stl**", under)},
    )
    assert chosen.undo.availability is UndoAvailability.POSSIBLE


def test_a_forgotten_file_is_not_followed(
    folder: Folder, knob: Path, session_factory: Factory, client: TestClient
) -> None:
    knob.unlink()
    folder.settle()
    item = missing_item(client, "knob.stl")

    assert client.post(f"{MISSING}/{item['id']}/forget").status_code == 204

    with session_factory() as session:
        files = session.scalars(select(library_models.ModelFile))
        assert [file.missing_since for file in files] == [None, None]

    folder.settle()
    assert missing(client) == {}

    copy_to(folder, "old/knob.stl")
    folder.settle()

    assert missing(client) == {}
    assert row_of(session_factory, "old/knob.stl").state == FileState.DUPLICATE
    assert count(session_factory, library_models.Model) == 2

    with session_factory() as session:
        forgotten = the_entry(session, "file.forgotten")
        assert entries(session, "file.moved", "file.returned") == []

    check_entry(
        forgotten,
        reads="Forgot **knob.stl** of [knob]",
        own={UUID(item["model_id"]): ("You forgot **knob.stl**", "")},
    )


def test_other_content_in_the_place_of_a_forgotten_file_is_a_new_import(
    folder: Folder, knob: Path, session_factory: Factory, client: TestClient
) -> None:
    knob.unlink()
    folder.settle()
    client.post(f"{MISSING}/{missing_item(client, 'knob.stl')['id']}/forget")

    copy_to(folder, "knob.stl")
    folder.settle()
    records = count(session_factory, ImportRecord)
    assert row_of(session_factory, "knob.stl").state != FileState.IMPORTED

    folder.write("knob.stl", b"a very different thing", shape="different")
    folder.settle()

    assert count(session_factory, ImportRecord) == records + 1
    assert row_of(session_factory, "knob.stl").state == FileState.IMPORTED


def test_only_a_missing_file_can_be_forgotten(
    folder: Folder, knob: Path, session_factory: Factory, client: TestClient
) -> None:
    there = row_of(session_factory, "knob.stl").id
    nowhere = UUID(int=0)

    assert client.post(f"{MISSING}/{there}/forget").status_code == 409
    assert client.post(f"{MISSING}/{nowhere}/forget").status_code == 404


def test_a_file_that_still_waits_for_an_answer_is_followed_too(
    folder: Folder, knob: Path, session_factory: Factory
) -> None:
    """The answer then finds the file in its new place."""
    waiting = folder.write("twin.stl", b"twin", shape="knob")
    folder.settle()
    row = row_of(session_factory, "twin.stl")
    assert row.model_file_id is None

    waiting.rename(folder.root / "renamed.stl")
    folder.settle()
    folder.scan()

    assert row_of(session_factory, "renamed.stl").state == FileState.IMPORTED

    with session_factory() as session:
        record = session.scalars(
            select(ImportRecord).where(ImportRecord.file_name == "twin.stl")
        ).one()

    assert record.watched_path == "renamed.stl"


def test_nothing_in_the_folder_is_changed(folder: Folder, knob: Path, client: TestClient) -> None:
    knob.unlink()
    copy_to(folder, "a/knob.stl")
    copy_to(folder, "b/knob.stl")
    before = everything_in(folder.root)

    folder.change_disk()
    folder.settle()
    assert folder.confirm_disk(client).status_code == 200
    folder.settle()
    folder.scan()
    item = missing_item(client, "knob.stl")
    client.post(f"{MISSING}/{item['id']}/use-place", json={"place_id": item["places"][0]["id"]})
    folder.settle()

    assert everything_in(folder.root) == before


def everything_in(root: Path) -> dict[str, tuple[int, bytes]]:
    return {
        str(path.relative_to(root)): (
            path.stat().st_mtime_ns,
            path.read_bytes() if path.is_file() else b"",
        )
        for path in [root, *root.rglob("*")]
    }
