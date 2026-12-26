"""A watched file that goes back to an earlier version, and one that gets another part's bytes."""

from pathlib import Path
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.imports.models import ImportRecord
from filamentry.imports.watched_states import FileState
from filamentry.library import service as library
from tests.test_imports_folder_bytes import (
    files_in_place,
    library_files,
    library_rows,
    overwrite,
    revision_labels,
    swap,
    two_files,
)
from tests.test_imports_folder_moves import missing
from tests.test_imports_folder_swaps import answer_new_revision, newest_record, scan_often
from tests.test_imports_support import LibraryNotes, fake_reader, importer, library_notes
from tests.test_imports_watched import WATCHED, Folder, folder

__all__ = ["fake_reader", "folder", "importer", "library_notes", "two_files"]

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]


def save_version(folder: Folder, name: str, content: bytes, shape: str) -> ImportRecord:
    """Other bytes at this place, taken in as the next revision of its part."""
    folder.write(name, content, shape=shape)
    folder.settle()
    record = newest_record(folder.importer.session_factory)
    assert record.question is not None

    return record


@pytest.fixture
def two_versions(two_files: Folder, client: TestClient) -> Folder:
    """``a.stl`` holds the second revision of its part; the first one is not in the folder."""
    answer_new_revision(client, save_version(two_files, "a.stl", b"a, second", "a-2"))

    return two_files


@pytest.fixture
def two_parts(two_files: Folder, client: TestClient, session_factory: Factory) -> Folder:
    """``lid.stl`` and ``base.stl`` as two parts of one model."""
    two_files.write("base.stl", b"the base", shape="base")
    two_files.settle()
    model_id = files_in_place(session_factory)["base.stl"].model_id
    # The shape of ``a.stl``, so its import asks which model it belongs to.
    two_files.write("lid.stl", b"the lid", shape="a")
    two_files.settle()
    record = newest_record(session_factory)
    url = f"/api/v1/imports/records/{record.id}"
    answer = client.post(
        f"{url}/belongs-to", json={"version": record.version, "model_id": str(model_id)}
    )
    assert answer.status_code == 200, answer.text
    two_files.settle()
    record = newest_record(session_factory)

    # The shape is not the base's, so it asks what the file is.
    answer = client.post(
        f"{url}/revision",
        json={
            "version": record.version,
            "action": "new_part",
            "part_name": "Lid",
            "existing_part_name": "Base",
        },
    )
    assert answer.status_code == 200, answer.text
    two_files.settle()

    return two_files


def assert_unchanged_and_present(
    client: TestClient,
    session_factory: Factory,
    library_notes: LibraryNotes,
    before: dict[str, object],
    rows_before: tuple[int, int, int],
) -> None:
    assert library_files(session_factory) == before
    assert library_rows(session_factory) == rows_before
    assert missing(client) == {}
    assert not any(library_notes.missing.values())


def test_going_back_to_an_earlier_version_keeps_the_file_and_the_revision_in_use(
    two_versions: Folder,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
) -> None:
    before = library_files(session_factory)
    rows_before = library_rows(session_factory)
    revisions = revision_labels(session_factory)

    (two_versions.root / "a.stl").write_bytes(b"content of a")
    scan_often(two_versions)
    two_versions.settle()

    assert_unchanged_and_present(client, session_factory, library_notes, before, rows_before)
    assert revision_labels(session_factory) == revisions
    assert client.get(WATCHED).json()["duplicate_files"] == ["a.stl"]

    # Saved again without a change, it is still listed. The newer bytes make it the file as before.
    (two_versions.root / "a.stl").write_bytes(b"content of a")
    two_versions.settle()
    assert client.get(WATCHED).json()["duplicate_files"] == ["a.stl"]

    (two_versions.root / "a.stl").write_bytes(b"a, second")
    two_versions.settle()
    assert files_in_place(session_factory)["a.stl"].state == FileState.IMPORTED
    assert_unchanged_and_present(client, session_factory, library_notes, before, rows_before)


def test_a_file_that_went_back_is_still_followed_when_it_is_renamed(
    two_versions: Folder,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
) -> None:
    before = library_files(session_factory)
    (two_versions.root / "a.stl").write_bytes(b"content of a")
    two_versions.settle()

    (two_versions.root / "a.stl").rename(two_versions.root / "renamed.stl")
    scan_often(two_versions)

    assert library_files(session_factory)["renamed.stl"] == before["a.stl"]
    assert missing(client) == {}
    assert not any(library_notes.missing.values())


def test_a_file_that_was_written_over_and_then_gets_an_earlier_version_is_found_again(
    two_versions: Folder,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
) -> None:
    before = library_files(session_factory)
    overwrite(two_versions, "a.stl", with_the_bytes_of="b.stl")
    scan_often(two_versions)
    assert missing(client) == {"a.stl": []}

    (two_versions.root / "a.stl").write_bytes(b"content of a")
    two_versions.settle()

    assert library_files(session_factory) == before
    assert missing(client) == {}
    assert not any(library_notes.missing.values())


def part_of(session_factory: Factory, path: str) -> UUID:
    """The part that the library file at this place is a version of."""
    row = files_in_place(session_factory)[path]

    with session_factory() as session:
        revision_id = session.scalars(
            select(ImportRecord.revision_id).where(ImportRecord.model_file_id == row.model_file_id)
        ).one()
        assert revision_id is not None

        return library.revision_refs(session, [revision_id])[revision_id].part_id


@pytest.fixture
def two_versions_in_place(
    two_versions: Folder, client: TestClient, session_factory: Factory
) -> Folder:
    """``a.stl`` and ``first.stl`` are both library files of one part."""
    model_id = files_in_place(session_factory)["a.stl"].model_id
    record = save_version(two_versions, "first.stl", b"a, third", "a-2")
    answer = client.post(
        f"/api/v1/imports/records/{record.id}/belongs-to",
        json={"version": record.version, "model_id": str(model_id)},
    )
    assert answer.status_code == 200, answer.text
    two_versions.settle()
    assert newest_record(session_factory).question is None
    assert part_of(session_factory, "a.stl") == part_of(session_factory, "first.stl")

    return two_versions


@pytest.mark.parametrize("seen_halfway_at", [None, "a.stl", "first.stl"])
def test_two_versions_of_one_part_that_swap_names_are_both_followed(
    two_versions_in_place: Folder,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
    seen_halfway_at: str | None,
) -> None:
    folder = two_versions_in_place
    before = library_files(session_factory)
    rows_before = library_rows(session_factory)
    places = {folder.root / "a.stl", folder.root / "first.stl"}

    if seen_halfway_at is None:
        swap(*places)
    else:
        written_first = folder.root / seen_halfway_at
        [written_last] = places - {written_first}
        content_of_first = written_first.read_bytes()
        written_first.write_bytes(written_last.read_bytes())
        folder.settle()
        assert library_files(session_factory) == before
        written_last.write_bytes(content_of_first)

    scan_often(folder)

    assert library_files(session_factory) == {
        **before,
        "a.stl": before["first.stl"],
        "first.stl": before["a.stl"],
    }
    assert library_rows(session_factory) == rows_before
    assert missing(client) == {}
    assert not any(library_notes.missing.values())


def restart(session_factory: Factory) -> None:
    """A new worker has no open connections and remembers nothing but the database."""
    session_factory.kw["bind"].dispose()


def test_a_part_that_gets_the_bytes_of_another_part_is_missing_after_two_checks(
    two_parts: Folder,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
) -> None:
    before = files_in_place(session_factory)
    assert before["lid.stl"].model_id == before["base.stl"].model_id
    rows_before = library_rows(session_factory)

    overwrite(two_parts, "lid.stl", with_the_bytes_of="base.stl")
    two_parts.scan()
    two_parts.scan()
    assert missing(client) == {}
    restart(session_factory)
    two_parts.scan()

    assert missing(client) == {"lid.stl": []}
    assert library_rows(session_factory) == rows_before
    after = files_in_place(session_factory)
    assert after["base.stl"].model_file_id == before["base.stl"].model_file_id


def test_two_parts_of_one_model_that_swap_names_are_both_followed(
    two_parts: Folder,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
) -> None:
    before = library_files(session_factory)
    rows_before = library_rows(session_factory)
    lid: Path = two_parts.root / "lid.stl"

    swap(lid, two_parts.root / "base.stl")
    two_parts.scan()
    restart(session_factory)
    scan_often(two_parts)

    assert library_files(session_factory) == {
        **before,
        "lid.stl": before["base.stl"],
        "base.stl": before["lid.stl"],
    }
    assert library_rows(session_factory) == rows_before
    assert missing(client) == {}
    assert not any(library_notes.missing.values())
