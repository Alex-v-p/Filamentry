"""Files that take each other's place, also while an import still waits (D3, criterion 63)."""

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.imports.models import ImportRecord
from filamentry.imports.watched_states import FileState
from tests.test_imports_folder_bytes import (
    files_in_place,
    library_files,
    library_rows,
    overwrite,
    save_a_new_version,
    swap,
    two_files,
)
from tests.test_imports_folder_moves import knob, missing, row_of
from tests.test_imports_support import LibraryNotes, fake_reader, importer, library_notes
from tests.test_imports_watched import Folder, folder

__all__ = ["fake_reader", "folder", "importer", "knob", "library_notes", "two_files"]

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]


def scan_often(folder: Folder) -> None:
    for _ in range(4):
        folder.scan()


def assert_nothing_is_missing(client: TestClient, library_notes: LibraryNotes) -> None:
    assert missing(client) == {}
    assert not any(library_notes.missing.values())


def record_named(session_factory: Factory, file_name: str) -> ImportRecord:
    with session_factory() as session:
        return session.scalars(
            select(ImportRecord).where(ImportRecord.file_name == file_name)
        ).one()


def newest_record(session_factory: Factory) -> ImportRecord:
    with session_factory() as session:
        return session.scalars(select(ImportRecord).order_by(ImportRecord.id.desc())).all()[0]


def give_a_new_model(client: TestClient, record: ImportRecord) -> None:
    answer = client.post(
        f"/api/v1/imports/records/{record.id}/belongs-to",
        json={"version": record.version, "new_model_name": f"Model of {record.file_name}"},
    )
    assert answer.status_code == 200, answer.text


def answer_new_revision(client: TestClient, record: ImportRecord) -> None:
    url = f"/api/v1/imports/records/{record.id}"
    question: Any = client.get(url).json()["question"]
    answer = client.post(
        f"{url}/revision",
        json={
            "version": record.version,
            "action": "new_revision",
            "part_ids": question["part_ids"],
        },
    )
    assert answer.status_code == 200, answer.text


def add_waiting(folder: Folder, name: str, content: bytes = b"twin") -> Path:
    """A file with the shape of the knob, so its import asks which model it is."""
    path = folder.write(name, content, shape="knob")
    folder.settle()
    assert row_of(folder.importer.session_factory, name).model_file_id is None

    return path


def test_three_files_that_rotate_names_are_all_followed(
    two_files: Folder, session_factory: Factory, client: TestClient, library_notes: LibraryNotes
) -> None:
    two_files.write("c.stl", b"content of c", shape="c")
    two_files.settle()
    before = library_files(session_factory)
    rows_before = library_rows(session_factory)
    assert None not in before.values()

    aside = two_files.root / "a.aside"
    (two_files.root / "a.stl").rename(aside)
    (two_files.root / "c.stl").rename(two_files.root / "a.stl")
    (two_files.root / "b.stl").rename(two_files.root / "c.stl")
    aside.rename(two_files.root / "b.stl")
    scan_often(two_files)

    assert library_files(session_factory) == {
        "a.stl": before["c.stl"],
        "b.stl": before["a.stl"],
        "c.stl": before["b.stl"],
    }
    assert library_rows(session_factory) == rows_before
    assert_nothing_is_missing(client, library_notes)


@pytest.mark.parametrize("waiting_name", ["a-twin.stl", "twin.stl"])
@pytest.mark.parametrize("first_written", [None, "the knob", "the waiting file"])
def test_a_swap_with_a_file_that_waits_follows_both(
    folder: Folder,
    knob: Path,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
    waiting_name: str,
    first_written: str | None,
) -> None:
    waiting = add_waiting(folder, waiting_name)
    knob_before = row_of(session_factory, "knob.stl")
    rows_before = library_rows(session_factory)
    contents = {knob: waiting.read_bytes(), waiting: knob.read_bytes()}

    if first_written is None:
        swap(knob, waiting)
    else:
        first, second = (knob, waiting) if first_written == "the knob" else (waiting, knob)
        first.write_bytes(contents[first])
        folder.scan()
        second.write_bytes(contents[second])

    scan_often(folder)

    knob_after = row_of(session_factory, waiting_name)
    assert knob_after.model_file_id == knob_before.model_file_id
    assert knob_after.model_id == knob_before.model_id
    assert library_rows(session_factory) == rows_before
    assert_nothing_is_missing(client, library_notes)

    # The answer ties the new library file to the place where it is now.
    record = record_named(session_factory, waiting_name)
    assert record.watched_path == "knob.stl"
    give_a_new_model(client, record)

    answered = record_named(session_factory, waiting_name)
    place = row_of(session_factory, "knob.stl")
    assert answered.model_file_id is not None
    assert (place.model_id, place.model_file_id) == (answered.model_id, answered.model_file_id)

    # And the next save there is a version of that model.
    folder.write("knob.stl", b"twin, saved again", shape="twin-2")
    folder.settle()

    assert newest_record(session_factory).target_model_id == answered.model_id
    assert_nothing_is_missing(client, library_notes)


def test_two_files_that_both_wait_can_swap_names(
    folder: Folder, knob: Path, session_factory: Factory, client: TestClient
) -> None:
    first = add_waiting(folder, "first.stl", b"the first")
    second = add_waiting(folder, "second.stl", b"the second")

    swap(first, second)
    scan_often(folder)

    assert record_named(session_factory, "first.stl").watched_path == "second.stl"
    assert record_named(session_factory, "second.stl").watched_path == "first.stl"
    assert missing(client) == {}


def test_a_waiting_file_that_was_written_over_is_missing_once_it_is_answered(
    folder: Folder, knob: Path, session_factory: Factory, client: TestClient
) -> None:
    add_waiting(folder, "twin.stl")
    knob_file = row_of(session_factory, "knob.stl").model_file_id
    overwrite(folder, "twin.stl", with_the_bytes_of="knob.stl")
    scan_often(folder)
    assert missing(client) == {}

    give_a_new_model(client, record_named(session_factory, "twin.stl"))
    folder.scan()

    assert missing(client) == {"twin.stl": []}
    assert row_of(session_factory, "knob.stl").model_file_id == knob_file
    assert row_of(session_factory, "twin.stl").model_file_id is None

    # Found again, by the library file that the answer gave it.
    folder.write("old/twin.stl", b"twin", shape="knob")
    folder.settle()

    answered = record_named(session_factory, "twin.stl")
    assert row_of(session_factory, "old/twin.stl").model_file_id == answered.model_file_id
    assert missing(client) == {}


def test_a_waiting_file_that_is_saved_without_a_change_stays_that_import(
    folder: Folder, knob: Path, session_factory: Factory
) -> None:
    waiting = add_waiting(folder, "twin.stl")
    rows_before = library_rows(session_factory)
    waiting.unlink()
    waiting.write_bytes(b"twin")
    folder.settle()

    assert row_of(session_factory, "twin.stl").state == FileState.IMPORTED
    assert record_named(session_factory, "twin.stl").watched_path == "twin.stl"
    assert library_rows(session_factory) == rows_before


def test_a_version_that_waits_goes_along_in_a_swap(
    two_files: Folder,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
) -> None:
    before = library_files(session_factory)
    record = save_a_new_version(two_files)
    rows_before = library_rows(session_factory)

    swap(two_files.root / "a.stl", two_files.root / "b.stl")
    scan_often(two_files)

    assert library_files(session_factory) == {"a.stl": before["b.stl"], "b.stl": before["a.stl"]}
    assert library_rows(session_factory) == rows_before

    with session_factory() as session:
        waiting = session.get_one(ImportRecord, record.id)

    assert waiting.watched_path == "b.stl"
    answer_new_revision(client, waiting)

    with session_factory() as session:
        answered = session.get_one(ImportRecord, record.id)

    assert answered.model_file_id not in (None, before["a.stl"])
    assert library_files(session_factory)["b.stl"] == answered.model_file_id
    assert_nothing_is_missing(client, library_notes)


@pytest.mark.parametrize("turns_up_at", ["a.stl", "old/a.stl"])
@pytest.mark.parametrize("is_missing_first", [False, True])
def test_the_library_bytes_are_found_although_a_newer_save_waited(
    two_files: Folder,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
    turns_up_at: str,
    is_missing_first: bool,
) -> None:
    before = library_files(session_factory)
    record = save_a_new_version(two_files)
    overwrite(two_files, "a.stl", with_the_bytes_of="b.stl")
    two_files.settle()

    if is_missing_first:
        two_files.scan()
        assert missing(client) == {"a.stl": []}

    two_files.write(turns_up_at, b"content of a", shape="a")
    two_files.settle()

    assert library_files(session_factory)[turns_up_at] == before["a.stl"]
    assert files_in_place(session_factory)[turns_up_at].state == FileState.IMPORTED
    assert_nothing_is_missing(client, library_notes)

    # The newer save isn't in the folder any more, so its answer claims no place.
    with session_factory() as session:
        waiting = session.get_one(ImportRecord, record.id)

    assert (waiting.watched_path, waiting.displaced_file_id) == (None, None)


def test_two_places_with_the_library_bytes_are_both_offered(
    two_files: Folder, client: TestClient
) -> None:
    save_a_new_version(two_files)
    overwrite(two_files, "a.stl", with_the_bytes_of="b.stl")
    two_files.write("one.stl", b"content of a", shape="a")
    two_files.write("two.stl", b"content of a", shape="a")
    scan_often(two_files)

    assert missing(client) == {"a.stl": ["one.stl", "two.stl"]}
