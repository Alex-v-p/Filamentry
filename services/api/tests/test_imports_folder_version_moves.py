"""Versions of one part, or of one project, that are renamed over each other or moved away."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.imports import decisions, linking, watched_preview
from filamentry.imports.models import ImportRecord
from filamentry.imports.watched_preview import Group
from filamentry.imports.watched_states import FileState
from filamentry.library.contracts import PartKind
from tests.test_imports_folder_bytes import files_in_place, library_files, library_rows, two_files
from tests.test_imports_folder_moves import missing, missing_item
from tests.test_imports_folder_share_support import Share
from tests.test_imports_folder_swaps import answer_new_revision, newest_record, scan_often
from tests.test_imports_folder_versions import two_versions, two_versions_in_place
from tests.test_imports_support import (
    LibraryNotes,
    described,
    fake_reader,
    importer,
    library_notes,
)
from tests.test_imports_watched import Folder, folder

__all__ = [
    "fake_reader",
    "folder",
    "importer",
    "library_notes",
    "two_files",
    "two_versions",
    "two_versions_in_place",
]

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]

FIRST, SECOND, THIRD = b"content of a", b"a, second", b"a, third"


def assert_nothing_is_missing(client: TestClient, library_notes: LibraryNotes) -> None:
    assert missing(client) == {}
    assert not any(library_notes.missing.values())


# One version renamed over another


@pytest.mark.parametrize("old, new", [("a.stl", "first.stl"), ("first.stl", "a.stl")])
@pytest.mark.parametrize("is_new_missing_first", [False, True])
def test_a_version_that_is_renamed_over_another_one_is_followed(
    two_versions_in_place: Folder,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
    old: str,
    new: str,
    is_new_missing_first: bool,
) -> None:
    folder = two_versions_in_place
    before = library_files(session_factory)
    rows_before = library_rows(session_factory)

    if is_new_missing_first:
        (folder.root / new).unlink()
        scan_often(folder)
        assert missing(client) == {new: []}

    (folder.root / old).rename(folder.root / new)
    scan_often(folder)

    after = files_in_place(session_factory)
    assert after[new].model_file_id == before[old]
    assert after[new].state == FileState.IMPORTED
    assert old not in after
    assert library_rows(session_factory) == rows_before
    assert_nothing_is_missing(client, library_notes)


def test_a_version_that_was_copied_over_another_one_before_it_went_is_offered(
    two_versions_in_place: Folder,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
) -> None:
    folder = two_versions_in_place
    before = library_files(session_factory)
    (folder.root / "a.stl").write_bytes(THIRD)
    folder.settle()
    (folder.root / "first.stl").unlink()
    scan_often(folder)
    assert missing(client) == {"first.stl": ["a.stl"]}

    item = missing_item(client, "first.stl")
    answer = client.post(
        f"/api/v1/imports/watched/missing/{item['id']}/use-place",
        json={"place_id": item["places"][0]["id"]},
    )
    assert answer.status_code in (200, 204), answer.text
    scan_often(folder)

    assert library_files(session_factory)["a.stl"] == before["first.stl"]
    assert_nothing_is_missing(client, library_notes)


def test_swapped_versions_with_a_third_copy_stay_where_they_are(
    two_versions_in_place: Folder,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
) -> None:
    folder = two_versions_in_place
    (folder.root / "copy.stl").write_bytes(SECOND)
    folder.settle()
    before = library_files(session_factory)

    # Seen halfway. Then the bytes of ``a.stl`` are in two places, so neither is chosen.
    (folder.root / "a.stl").write_bytes(THIRD)
    folder.settle()
    (folder.root / "first.stl").write_bytes(SECOND)
    scan_often(folder)

    assert library_files(session_factory) == before
    assert_nothing_is_missing(client, library_notes)


# The newest version moved, and an earlier one is at its old place


@pytest.mark.parametrize("new_name", ["0-newer.stl", "newer.stl"])
def test_a_file_that_moved_is_followed_although_an_earlier_version_is_at_its_old_place(
    two_versions: Folder,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
    new_name: str,
) -> None:
    before = library_files(session_factory)
    place = two_versions.root / "a.stl"

    place.rename(two_versions.root / new_name)
    place.write_bytes(FIRST)
    scan_often(two_versions)

    after = library_files(session_factory)
    assert (after[new_name], after["a.stl"]) == (before["a.stl"], None)
    assert_nothing_is_missing(client, library_notes)

    # Only a copy was there, so nothing is lost with it.
    place.unlink()
    scan_often(two_versions)
    assert_nothing_is_missing(client, library_notes)


def test_a_copy_of_the_library_file_is_offered_when_the_place_that_went_back_is_gone(
    two_versions: Folder,
    client: TestClient,
) -> None:
    place = two_versions.root / "a.stl"
    place.write_bytes(FIRST)
    two_versions.settle()
    (two_versions.root / "newer.stl").write_bytes(SECOND)
    two_versions.settle()
    assert missing(client) == {}

    place.unlink()
    scan_often(two_versions)

    assert missing(client) == {"a.stl": ["newer.stl"]}


# A share that is away


def test_a_swap_with_a_file_in_a_share_that_is_away_waits_for_the_share(
    two_versions_in_place: Folder,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = two_versions_in_place
    on_share = "shares/nas/first.stl"
    share = Share(folder, tmp_path / "away", monkeypatch)
    share.path.mkdir(parents=True)
    (folder.root / "first.stl").rename(folder.root / on_share)
    scan_often(folder)
    before = library_files(session_factory)
    assert None not in before.values()

    (folder.root / on_share).write_bytes(SECOND)
    folder.settle()
    share.unmount()
    folder.scan()
    (folder.root / "a.stl").write_bytes(THIRD)
    scan_often(folder)

    assert library_files(session_factory) == before
    assert_nothing_is_missing(client, library_notes)

    share.mount()
    scan_often(folder)

    assert library_files(session_factory) == {
        **before,
        "a.stl": before[on_share],
        on_share: before["a.stl"],
    }
    assert_nothing_is_missing(client, library_notes)


# Projects of several parts


def write_box(folder: Folder, name: str, content: bytes, lid_shape: str) -> None:
    folder.write(name, content)
    folder.importer.reader.results[content] = described(
        {"lid": ("Lid", lid_shape)}, {"base": ("Base", "base")}, shape=f"box-{lid_shape}"
    )


def confirm_parts(session_factory: Factory, record: ImportRecord) -> None:
    assert record.question is not None
    choices = [
        linking.PartChoice(part["name"], 1, PartKind.NEEDED, tuple(part["object_keys"]))
        for part in record.question["parts"]
    ]

    with session_factory() as session, session.begin():
        decisions.confirm_parts(session, OWNER, record.id, record.version, choices)


@pytest.fixture
def box(folder: Folder, session_factory: Factory) -> Folder:
    """A project with a lid and a base, renamed after its import."""
    write_box(folder, "box v1.3mf", b"box, first", "lid")
    folder.write("keep.3mf", b"keep", shape="keep")
    folder.settle()
    folder.accept_all()

    with session_factory() as session:
        record = session.scalars(
            select(ImportRecord).where(ImportRecord.file_name == "box v1.3mf")
        ).one()

    confirm_parts(session_factory, record)
    (folder.root / "box v1.3mf").rename(folder.root / "box.3mf")
    scan_often(folder)

    return folder


def test_a_renamed_project_that_goes_back_to_an_earlier_version_is_not_missing(
    box: Folder,
    session_factory: Factory,
    client: TestClient,
    library_notes: LibraryNotes,
) -> None:
    write_box(box, "box.3mf", b"box, second", "lid-2")
    box.settle()
    answer_new_revision(client, newest_record(session_factory))
    before = library_files(session_factory)
    rows_before = library_rows(session_factory)

    (box.root / "box.3mf").write_bytes(b"box, first")
    scan_often(box)

    assert library_files(session_factory) == before
    assert library_rows(session_factory) == rows_before
    assert_nothing_is_missing(client, library_notes)


def test_a_project_written_over_with_another_one_of_the_same_name_is_missing(
    folder: Folder,
    session_factory: Factory,
    client: TestClient,
) -> None:
    lid, base = ("Lid", "lid"), ("Base", "base")
    # The same parts on other plates, so each file is a project of its own.
    kits = {
        "one/kit.3mf": described({"base": base}, {"lid": lid}, shape="kit one"),
        "two/kit.3mf": described({"lid*2": lid}, {"base*2": base}, shape="kit two"),
    }

    for path, parsed in kits.items():
        folder.write(path, path.encode())
        folder.importer.reader.results[path.encode()] = parsed

    folder.settle()

    with session_factory() as session, session.begin():
        watched_preview.accept_preview(session, [Group("Kit", tuple(kits))])

    folder.scan()

    with session_factory() as session:
        one, two = session.scalars(select(ImportRecord).order_by(ImportRecord.watched_path)).all()

    assert (one.model_id, one.file_name) == (two.model_id, two.file_name)
    assert (one.revision_id, two.revision_id) == (None, None)
    assert one.project_id != two.project_id

    (folder.root / "one/kit.3mf").write_bytes(b"two/kit.3mf")
    scan_often(folder)

    assert missing(client) == {"one/kit.3mf": []}
