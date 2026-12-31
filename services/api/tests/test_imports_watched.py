from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.settings import get_settings
from filamentry.imports import service, views, watched, watched_preview
from filamentry.imports.attaching import QuestionKind
from filamentry.imports.models import ImportRecord, WatchedFile, WatchedFolder
from filamentry.imports.watched_files import ScanSummary
from filamentry.library import models as library_models
from filamentry.library import service as library
from tests.test_imports_support import (
    Importer,
    LibraryNotes,
    fake_reader,
    importer,
    library_notes,
    plate,
    project,
)

__all__ = ["fake_reader", "importer", "library_notes"]

pytestmark = pytest.mark.postgres

START = datetime(2026, 1, 1, tzinfo=UTC)
WATCHED = "/api/v1/imports/watched"


class Folder:
    """The watched root plus a clock that moves well past the stability wait between scans."""

    def __init__(self, importer: Importer) -> None:
        self.importer = importer
        self.root: Path = get_settings().watched_dir
        self.now = START

    def write(self, name: str, content: bytes, shape: str = "shape-1") -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        self.importer.reader.results[content] = project(plate("1", grams="5"), shape=shape)

        return path

    def change_disk(self) -> None:
        """As if the last good check was on a disk with another device number."""
        with self.importer.session_factory() as session, session.begin():
            folder = session.get_one(WatchedFolder, 1)
            device, rest = str(folder.root_identity).split(":", maxsplit=1)
            folder.root_identity = f"{int(device) + 1}:{rest}"

    def confirm_disk(self, client: TestClient) -> Response:
        """Yes to the question about another disk that the page shows now."""
        question_id = client.get(WATCHED).json()["disk_question_id"]

        answer: Response = client.post(
            f"{WATCHED}/trust-root", json={"disk_question_id": question_id}
        )

        return answer

    def scan(self) -> ScanSummary:
        """Also before the first look was accepted, when the worker doesn't look by itself."""
        self.now += timedelta(minutes=1)
        summary = watched.check(self.importer.session_factory, None, self.now)
        self.importer.run()

        return summary

    def settle(self) -> ScanSummary:
        """Two scans: one to see the files, one to take what did not change."""
        self.scan()

        return self.scan()

    def accept_all(self) -> None:
        with self.importer.session_factory() as session, session.begin():
            watched_preview.accept_preview(session)

        self.scan()


@pytest.fixture
def folder(importer: Importer) -> Folder:
    return Folder(importer)


def count(session_factory: sessionmaker[Session], model: type) -> int:
    with session_factory() as session:
        return session.scalar(select(func.count()).select_from(model)) or 0


def test_the_first_scan_only_proposes_groups_by_folder_and_name(
    folder: Folder, session_factory: sessionmaker[Session]
) -> None:
    folder.write("rail/rail.3mf", b"rail")
    folder.write("rail/rail.stl", b"rail-stl")
    folder.write("vase.stl", b"vase")
    folder.settle()

    with session_factory() as session:
        groups = watched_preview.proposed_groups(session)

    assert sorted(len(group.paths) for group in groups) == [1, 2]
    assert count(session_factory, library_models.Model) == 0

    folder.accept_all()

    assert count(session_factory, library_models.Model) == 2
    assert count(session_factory, library_models.ModelFile) == 3


def test_a_file_still_being_copied_is_imported_once_when_complete(
    folder: Folder, session_factory: sessionmaker[Session]
) -> None:
    folder.write("a.3mf", b"a")
    folder.settle()
    folder.accept_all()

    folder.write("b.3mf", b"half")
    folder.scan()
    folder.write("b.3mf", b"half and the rest", shape="b")
    folder.scan()
    assert count(session_factory, ImportRecord) == 1

    folder.settle()
    folder.scan()

    assert count(session_factory, ImportRecord) == 2


@pytest.mark.parametrize("how", ["emptied", "gone"])
def test_a_folder_that_looks_gone_changes_nothing(
    folder: Folder, library_notes: LibraryNotes, how: str
) -> None:
    path = folder.write("a.3mf", b"a")
    folder.settle()
    folder.accept_all()

    path.unlink()

    if how == "gone":
        folder.root.rmdir()

    for _ in range(3):
        summary = folder.scan()

    assert not summary.available
    assert library_notes.missing == {}


def test_a_renamed_file_stays_the_same_model_and_a_changed_one_keeps_the_old_bytes(
    folder: Folder, library_notes: LibraryNotes, session_factory: sessionmaker[Session]
) -> None:
    path = folder.write("a.3mf", b"a")
    folder.write("keep.3mf", b"keep", shape="keep")
    folder.settle()
    folder.accept_all()

    path.rename(folder.root / "renamed.3mf")
    folder.settle()
    folder.scan()

    assert count(session_factory, library_models.Model) == 2
    assert count(session_factory, ImportRecord) == 2
    assert not any(library_notes.missing.values())

    folder.write("renamed.3mf", b"changed", shape="shape-9")
    folder.settle()

    assert count(session_factory, library_models.StoredFile) == 3

    with session_factory() as session:
        newest = session.scalars(select(ImportRecord).order_by(ImportRecord.id.desc())).first()

    assert newest is not None and newest.question is not None
    assert newest.question["kind"] == QuestionKind.NEW_REVISION


def test_a_deleted_file_is_marked_missing_and_keeps_its_plates(
    folder: Folder, library_notes: LibraryNotes, session_factory: sessionmaker[Session]
) -> None:
    path = folder.write("a.3mf", b"a")
    folder.write("keep.3mf", b"keep", shape="keep")
    folder.settle()
    folder.accept_all()

    path.unlink()
    folder.settle()

    assert list(library_notes.missing.values()) == [True]

    with session_factory() as session:
        gone = session.scalars(select(WatchedFile).where(WatchedFile.path == "a.3mf")).one()
        assert gone.model_id is not None
        plates = service.plates_for_model(session, gone.model_id)

    assert len(plates) == 1


def test_links_are_listed_and_never_followed(folder: Folder, tmp_path: Path) -> None:
    outside = tmp_path / "private.stl"
    outside.write_bytes(b"outside")
    (folder.root / "link.stl").symlink_to(outside)
    (folder.root / "linked-folder").symlink_to(tmp_path)

    summary = folder.settle()

    assert len(summary.skipped) == 2
    assert count(folder.importer.session_factory, WatchedFile) == 0


@pytest.mark.parametrize("content", [b"", b"x" * 100])
def test_a_file_that_cannot_be_stored_is_listed_and_not_copied_again(
    folder: Folder, monkeypatch: pytest.MonkeyPatch, content: bytes
) -> None:
    monkeypatch.setenv("FILAMENTRY_MAX_UPLOAD_BYTES", "10")
    get_settings.cache_clear()
    folder.write("big.3mf", content)
    folder.settle()
    copies: list[object] = []
    monkeypatch.setattr(library, "store_file", lambda *args: copies.append(args))

    folder.scan()
    folder.scan()

    with folder.importer.session_factory() as session:
        (skipped,) = views.watched_status(session).skipped

    assert skipped.startswith("big.3mf (")
    assert copies == []


def test_the_preview_is_adjusted_and_accepted_over_http(
    folder: Folder, session_factory: sessionmaker[Session], client: TestClient
) -> None:
    folder.write("vase.3mf", b"vase", shape="vase")
    folder.write("lid.3mf", b"lid", shape="lid")
    folder.write("spare.3mf", b"spare", shape="spare")
    assert client.post("/api/v1/imports/watched/scan").status_code == 202
    folder.settle()

    assert len(client.get("/api/v1/imports/watched/preview").json()["groups"]) == 3

    groups = {"groups": [{"name": "Vase set", "paths": ["vase.3mf", "lid.3mf"]}]}
    accepted = client.post("/api/v1/imports/watched/preview/accept", json=groups)
    repeated = client.post("/api/v1/imports/watched/preview/accept", json=groups)
    folder.scan()

    assert (accepted.json()["accepted_files"], repeated.json()["accepted_files"]) == (2, 0)
    assert client.get("/api/v1/imports/watched").json()["proposed_files"] == 1
    assert count(session_factory, library_models.Model) == 1
    assert count(session_factory, ImportRecord) == 2


def test_saving_over_a_watched_copy_of_a_known_file_proposes_a_version(
    folder: Folder, session_factory: sessionmaker[Session]
) -> None:
    folder.write("other.3mf", b"other", shape="other")
    folder.settle()
    folder.accept_all()
    folder.importer.one("rail.3mf", b"rail", project(plate("1"), shape="rail"))
    folder.write("rail.3mf", b"rail", shape="rail")
    folder.settle()
    models = count(session_factory, library_models.Model)

    folder.write("rail.3mf", b"rail-2", shape="rail-2")
    folder.settle()

    assert count(session_factory, library_models.Model) == models

    with session_factory() as session:
        newest = session.scalars(select(ImportRecord).order_by(ImportRecord.id.desc())).first()

    assert newest is not None and newest.question is not None
    assert newest.question["kind"] == QuestionKind.NEW_REVISION


def test_a_newer_save_replaces_the_one_still_waiting_for_an_answer(
    folder: Folder, session_factory: sessionmaker[Session]
) -> None:
    folder.write("other.3mf", b"other", shape="other")
    folder.settle()
    folder.accept_all()
    folder.importer.one("known.3mf", b"known", project(plate("1"), shape="twin"))
    folder.write("new.3mf", b"new", shape="twin")
    folder.settle()
    records = count(session_factory, ImportRecord)

    folder.write("new.3mf", b"new and more", shape="twin")
    folder.settle()

    assert count(session_factory, ImportRecord) == records
