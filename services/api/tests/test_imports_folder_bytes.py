"""A watched file is what its bytes are, not what it is called (D3, criterion 63)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.imports.models import ImportRecord, WatchedFile
from filamentry.imports.watched_states import FileState
from filamentry.library import models as library_models
from tests.test_imports_folder_moves import MISSING, missing, missing_item
from tests.test_imports_support import LibraryNotes, fake_reader, importer, library_notes
from tests.test_imports_watched import WATCHED, Folder, count, folder

__all__ = ["fake_reader", "folder", "importer", "library_notes"]

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]


@pytest.fixture
def two_files(folder: Folder) -> Folder:
    """``a.stl`` and ``b.stl``, each a model of its own."""
    folder.write("a.stl", b"content of a", shape="a")
    folder.write("b.stl", b"content of b", shape="b")
    folder.settle()
    folder.accept_all()

    return folder


def files_in_place(session_factory: Factory) -> dict[str, WatchedFile]:
    with session_factory() as session:
        rows = session.scalars(select(WatchedFile).where(~WatchedFile.is_displaced))

        return {row.path: row for row in rows}


def library_files(session_factory: Factory) -> dict[str, object]:
    """Which library file each place in the folder is. None for a copy."""
    return {path: row.model_file_id for path, row in files_in_place(session_factory).items()}


def overwrite(folder: Folder, name: str, with_the_bytes_of: str) -> None:
    """As a file manager does it: the earlier file at that place is gone."""
    content = (folder.root / with_the_bytes_of).read_bytes()
    (folder.root / name).write_bytes(content)


def swap(first: Path, second: Path) -> None:
    aside = first.with_suffix(".aside")
    first.rename(aside)
    second.rename(first)
    aside.rename(second)


def library_rows(session_factory: Factory) -> tuple[int, int, int]:
    return (
        count(session_factory, ImportRecord),
        count(session_factory, library_models.Model),
        count(session_factory, library_models.ModelFile),
    )


def test_two_files_that_swap_names_are_both_followed(
    two_files: Folder, session_factory: Factory, client: TestClient, library_notes: LibraryNotes
) -> None:
    before = library_files(session_factory)
    rows_before = library_rows(session_factory)

    swap(two_files.root / "a.stl", two_files.root / "b.stl")

    for _ in range(4):
        two_files.scan()

    assert library_files(session_factory) == {"a.stl": before["b.stl"], "b.stl": before["a.stl"]}
    assert library_rows(session_factory) == rows_before
    assert missing(client) == {}
    assert not any(library_notes.missing.values())


def test_a_swap_that_a_check_sees_halfway_ends_the_same(
    two_files: Folder, session_factory: Factory, client: TestClient, library_notes: LibraryNotes
) -> None:
    before = library_files(session_factory)
    rows_before = library_rows(session_factory)
    content_of_a = (two_files.root / "a.stl").read_bytes()

    overwrite(two_files, "a.stl", with_the_bytes_of="b.stl")
    two_files.scan()
    (two_files.root / "b.stl").write_bytes(content_of_a)

    for _ in range(4):
        two_files.scan()

    assert library_files(session_factory) == {"a.stl": before["b.stl"], "b.stl": before["a.stl"]}
    assert library_rows(session_factory) == rows_before
    assert missing(client) == {}
    assert not any(library_notes.missing.values())


def test_a_file_written_over_with_another_known_one_is_missing(
    two_files: Folder, session_factory: Factory, client: TestClient, library_notes: LibraryNotes
) -> None:
    before = files_in_place(session_factory)
    rows_before = library_rows(session_factory)

    overwrite(two_files, "a.stl", with_the_bytes_of="b.stl")
    two_files.settle()
    two_files.scan()

    assert missing(client) == {"a.stl": []}
    assert list(library_notes.missing.values()) == [True]
    assert library_rows(session_factory) == rows_before

    # The place is listed as what it holds now, and the other file is untouched.
    status = client.get(WATCHED).json()
    assert status["duplicate_files"] == ["a.stl"]
    after = files_in_place(session_factory)
    assert after["a.stl"].model_id == before["b.stl"].model_id
    assert after["b.stl"].model_file_id == before["b.stl"].model_file_id


@pytest.mark.parametrize("new_name", ["0.stl", "old/a.stl"])
def test_bytes_that_were_written_over_are_followed_to_where_they_turn_up(
    two_files: Folder,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
    new_name: str,
) -> None:
    """``a.stl`` moves away and a copy of ``b.stl`` takes its name, in one go."""
    before = library_files(session_factory)
    (two_files.root / new_name).parent.mkdir(exist_ok=True)
    (two_files.root / "a.stl").rename(two_files.root / new_name)
    overwrite(two_files, "a.stl", with_the_bytes_of="b.stl")

    for _ in range(3):
        two_files.scan()

    assert library_files(session_factory)[new_name] == before["a.stl"]
    assert missing(client) == {}
    assert not any(library_notes.missing.values())


def test_a_file_renamed_over_another_takes_its_own_model_along(
    two_files: Folder, session_factory: Factory, client: TestClient
) -> None:
    before = library_files(session_factory)

    (two_files.root / "b.stl").rename(two_files.root / "a.stl")
    two_files.settle()
    two_files.scan()

    assert library_files(session_factory) == {"a.stl": before["b.stl"]}
    assert missing(client) == {"a.stl": []}


def test_a_file_that_gets_its_bytes_back_is_found_again(
    two_files: Folder, session_factory: Factory, client: TestClient, library_notes: LibraryNotes
) -> None:
    before = library_files(session_factory)
    rows_before = library_rows(session_factory)
    content_of_a = (two_files.root / "a.stl").read_bytes()
    overwrite(two_files, "a.stl", with_the_bytes_of="b.stl")
    two_files.settle()
    two_files.scan()

    (two_files.root / "a.stl").write_bytes(content_of_a)
    two_files.settle()

    assert library_files(session_factory) == before
    assert library_rows(session_factory) == rows_before
    assert missing(client) == {}
    assert not any(library_notes.missing.values())


def test_a_written_over_file_can_be_forgotten(two_files: Folder, client: TestClient) -> None:
    overwrite(two_files, "a.stl", with_the_bytes_of="b.stl")
    two_files.settle()
    two_files.scan()
    item = missing_item(client, "a.stl")

    assert client.post(f"{MISSING}/{item['id']}/forget").status_code == 204
    two_files.settle()

    assert missing(client) == {}


def save_a_new_version(folder: Folder) -> ImportRecord:
    """``a.stl`` gets other bytes, and the import asks whether that is a new revision."""
    folder.write("a.stl", b"a, saved again", shape="a-2")
    folder.settle()

    with folder.importer.session_factory() as session:
        newest = session.scalars(select(ImportRecord).order_by(ImportRecord.id.desc())).first()

    assert newest is not None and newest.question is not None

    return newest


def revision_labels(session_factory: Factory) -> list[tuple[object, str]]:
    with session_factory() as session:
        rows = session.scalars(select(library_models.Revision).order_by(library_models.Revision.id))

        return [(row.part_id, row.label) for row in rows]


def test_bytes_of_an_earlier_revision_change_nothing_in_the_model(
    two_files: Folder, session_factory: Factory, client: TestClient
) -> None:
    content_of_a = (two_files.root / "a.stl").read_bytes()
    record = save_a_new_version(two_files)
    url = f"/api/v1/imports/records/{record.id}"
    part_ids = client.get(url).json()["question"]["part_ids"]
    answer = {"version": record.version, "action": "new_revision", "part_ids": part_ids}
    assert client.post(f"{url}/revision", json=answer).status_code == 200
    rows_before = library_rows(session_factory)
    revisions = revision_labels(session_factory)

    (two_files.root / "a.stl").write_bytes(content_of_a)
    two_files.settle()

    assert library_rows(session_factory) == rows_before
    assert revision_labels(session_factory) == revisions
    assert client.get(WATCHED).json()["duplicate_files"] == ["a.stl"]
    assert files_in_place(session_factory)["a.stl"].model_id == record.target_model_id


@pytest.mark.parametrize("then_saved_again", [False, True])
def test_a_version_that_still_waits_can_be_taken_back(
    two_files: Folder,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
    then_saved_again: bool,
) -> None:
    before = library_files(session_factory)
    content_of_a = (two_files.root / "a.stl").read_bytes()
    record = save_a_new_version(two_files)
    rows_before = library_rows(session_factory)

    (two_files.root / "a.stl").write_bytes(content_of_a)
    two_files.settle()

    if then_saved_again:
        two_files.write("a.stl", b"a, saved again", shape="a-2")
        two_files.settle()

    two_files.scan()

    assert library_rows(session_factory) == rows_before
    assert library_files(session_factory) == before
    assert files_in_place(session_factory)["a.stl"].state == FileState.IMPORTED
    assert missing(client) == {}
    assert not any(library_notes.missing.values())

    with session_factory() as session:
        waiting = session.get_one(ImportRecord, record.id)

    assert waiting.watched_path == ("a.stl" if then_saved_again else None)
