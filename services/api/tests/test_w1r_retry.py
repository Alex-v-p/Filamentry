""" "Try again" after a failed first read moves the file into its version (I420)."""

from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.database import unit_of_work
from filamentry.imports import decisions, intake
from filamentry.imports.models import ImportRecord, SlicerProject
from filamentry.imports.parsing.types import ParsedFile, ParseRefused
from tests.test_imports_support import (
    Importer,
    LibraryNotes,
    described,
    fake_reader,
    importer,
    library_notes,
    plate,
    project,
)
from tests.test_imports_watched import Folder, folder

pytestmark = pytest.mark.postgres
__all__ = ["fake_reader", "folder", "importer", "library_notes"]

REFUSED = ParseRefused("unreadable", "Couldn't read this file.")

Factory = sessionmaker[Session]


def _try_again(importer: Importer, record_id: UUID, content: bytes, found: Any) -> Any:
    importer.reader.results[content] = found

    with unit_of_work(importer.session_factory) as session:
        intake.retry(session, OWNER, decisions.load_record(session, record_id))

    importer.run()

    return importer.record(record_id)


def _one_shape() -> ParsedFile:
    return project(plate("1", grams="5"))


def _files_of_versions(client: TestClient, model_id: UUID) -> list[list[str]]:
    """The files per version, after checking that none is also with the model as a whole."""
    model = client.get(f"/api/v1/library/models/{model_id}").json()
    assert model["files"] == []

    return [
        [file["id"] for file in revision["files"]]
        for part in model["parts"]
        for revision in part["revisions"]
    ]


def test_the_file_is_in_the_version_that_the_next_try_makes(
    client: TestClient, importer: Importer, session_factory: Factory
) -> None:
    normal = importer.one("normal.3mf", b"normal", project(plate("1"), shape="other"))
    failed = importer.one("comb.3mf", b"comb", REFUSED)
    assert normal.revision_id is not None and failed.revision_id is None

    record = _try_again(importer, failed.id, b"comb", _one_shape())

    assert record.status == "done"
    assert record.model_id == failed.model_id
    assert record.revision_id is not None
    assert record.model_file_id == failed.model_file_id
    assert _files_of_versions(client, record.model_id) == [[str(record.model_file_id)]]

    with session_factory() as session:
        stored = session.get_one(SlicerProject, record.project_id)
        assert (stored.revision_id, stored.model_file_id) == (
            record.revision_id,
            record.model_file_id,
        )


def test_the_same_after_several_failed_tries(client: TestClient, importer: Importer) -> None:
    record = importer.one("comb.3mf", b"comb", REFUSED)
    record = _try_again(importer, record.id, b"comb", REFUSED)
    assert (record.status, record.revision_id) == ("failed", None)

    record = _try_again(importer, record.id, b"comb", _one_shape())

    assert _files_of_versions(client, record.model_id) == [[str(record.model_file_id)]]


def test_a_file_with_several_parts_stays_with_the_whole_model(
    client: TestClient, importer: Importer
) -> None:
    failed = importer.one("box.3mf", b"box", REFUSED)
    record = _try_again(
        importer, failed.id, b"box", described({"1": ("lid", "lid"), "2": ("base", "base")})
    )

    assert record.question["kind"] == "parts"
    assert (record.model_file_id, record.revision_id) == (failed.model_file_id, None)


def test_a_watched_file_keeps_one_reference_and_is_marked_missing_when_it_goes(
    client: TestClient,
    importer: Importer,
    folder: Folder,
    library_notes: LibraryNotes,
    session_factory: Factory,
) -> None:
    path = folder.write("comb.3mf", b"comb")
    # Without a second file the folder would look gone, and nothing is marked.
    folder.write("keep.3mf", b"keep", shape="keep")
    importer.reader.results[b"comb"] = REFUSED
    folder.settle()
    folder.accept_all()

    with session_factory() as session:
        statement = select(ImportRecord).where(ImportRecord.watched_path == "comb.3mf")
        failed = session.scalars(statement).one()

    record = _try_again(importer, failed.id, b"comb", _one_shape())

    assert _files_of_versions(client, record.model_id) == [[str(failed.model_file_id)]]

    path.unlink()
    folder.settle()

    assert library_notes.missing == {failed.model_file_id: True}
