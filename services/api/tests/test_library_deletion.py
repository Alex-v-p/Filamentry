"""Deleting a model for good, and downloading its files as one zip."""

import io
import zipfile
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.core.jobs import JobRegistry, Lane, run_next_job
from filamentry.demo.data import fixed_id
from filamentry.demo.files import open_file
from filamentry.demo.library_data import SLEEVE_A
from filamentry.demo.seed import load_demo
from filamentry.library import service as library
from filamentry.library.contracts import (
    DerivativeKind,
    FileRole,
    LibraryQuery,
    NewModel,
    NewModelFile,
    NewRevision,
)
from filamentry.library.jobs import register
from filamentry.library.models import StoredFile, UndoRow
from filamentry.library.storage import original_path
from tests.test_activity_sentences_support import the_entry, written_out

pytestmark = pytest.mark.postgres


def add_with_file(session: Session, name: str, *contents: bytes, file: str = "part.stl") -> UUID:
    created = library.create_model(session, OWNER, NewModel(name, notes="Private."))
    revision_id = library.add_revision(session, OWNER, NewRevision(created.part_id, "1"))

    for content in contents:
        stored = library.store_file(session, io.BytesIO(content))
        library.attach_file(
            session,
            OWNER,
            NewModelFile(created.model_id, revision_id, stored.id, file, FileRole.MODEL),
        )

    return created.model_id


def test_the_first_sleeve_goes_and_the_file_it_shares_stays(session: Session) -> None:
    load_demo(session)
    first_try = fixed_id("model:first-sleeve")

    with open_file(SLEEVE_A, ()) as stream:
        shared = library.store_file(session, stream)

    preview = library.deletion_preview(session, first_try)
    [gone] = preview.files_deleted
    [kept] = preview.files_kept

    assert (preview.tags, preview.prints, preview.revisions) == (2, 1, 1)
    assert (gone.name, gone.size_bytes) == ("sleeve-draft.step", 412_000)
    assert (kept.name, kept.used_by) == ("sleeve-a.stl", ("Split Ethernet sleeve",))

    library.delete_model(session, OWNER, first_try)

    counts = library.library_counts(session)
    assert (counts.all_models, counts.archived) == (13, 2)
    [part] = library.model_context(session, fixed_id("model:sleeve")).parts
    assert part.revisions[0].file_names == ("sleeve-a.stl",)
    assert library.stored_file_path(session, shared.id).is_file()
    entry = the_entry(session, "model.deleted")
    assert written_out(entry.sentence) == "Deleted [Cable sleeve, first try]"
    assert written_out(entry.detail) == "1 print and the filament used stay in the history."
    assert entry.undo.reason == "not_offered"


def test_only_an_archived_model_can_be_deleted(session: Session) -> None:
    model_id = add_with_file(session, "Comb", b"comb")

    with pytest.raises(ConflictError) as refusal:
        library.delete_model(session, OWNER, model_id)

    assert refusal.value.code == "not_archived"
    assert library.library_counts(session).all_models == 1


def test_files_that_others_hold_stay(session: Session) -> None:
    model_id = add_with_file(session, "Comb", b"photo", b"waiting", b"own")
    library.set_archived(session, OWNER, model_id, True)
    photo, waiting, own = (
        library.store_file(session, io.BytesIO(content)).id
        for content in (b"photo", b"waiting", b"own")
    )
    library.hold_file(session, photo, "attempt_photo", uuid4())

    library.delete_model(session, OWNER, model_id, still_used=[waiting])

    left = set(session.scalars(select(StoredFile.id)))
    assert left == {photo, waiting}
    assert own not in left


def test_nothing_about_the_model_is_kept_for_an_undo(session: Session) -> None:
    comb, clip = add_with_file(session, "Comb"), add_with_file(session, "Clip")
    tagged = library.bulk_tags(session, OWNER, [comb, clip], ["desk"], [])
    library.set_archived(session, OWNER, comb, True)

    library.delete_model(session, OWNER, comb)

    assert {row.model_id for row in session.scalars(select(UndoRow))} == {clip}
    # The other model still gets back what it had.
    assert tagged.event_id is not None
    library.undo(session, OWNER, tagged.event_id)
    assert library.ranked_models(session, LibraryQuery(text="desk")).model_ids == ()


def test_the_bytes_go_after_the_deletion_is_stored(session_factory: sessionmaker[Session]) -> None:
    registry = JobRegistry()
    register(registry)

    with session_factory.begin() as session:
        model_id = add_with_file(session, "Comb", b"again", b"gone")
        library.set_archived(session, OWNER, model_id, True)
        paths = {
            content: original_path(library.store_file(session, io.BytesIO(content)).sha256)
            for content in (b"again", b"gone")
        }

    with session_factory() as session:
        library.delete_model(session, OWNER, model_id)
        session.rollback()

    assert not run_next_job(session_factory, registry, Lane.BACKGROUND)

    with session_factory.begin() as session:
        library.delete_model(session, OWNER, model_id)

    assert all(path.is_file() for path in paths.values())

    # Added again before the job ran, so these bytes are in use.
    with session_factory.begin() as session:
        library.store_file(session, io.BytesIO(b"again"))

    while run_next_job(session_factory, registry, Lane.BACKGROUND):
        pass

    assert (paths[b"again"].is_file(), paths[b"gone"].is_file()) == (True, False)


def test_derived_files_go_with_the_original(session: Session) -> None:
    model_id = add_with_file(session, "Comb", b"comb")
    stored = library.store_file(session, io.BytesIO(b"comb"))
    library.record_derivative(
        session, stored.id, DerivativeKind.THUMBNAIL, "imports/x.webp", "image/webp"
    )
    library.set_archived(session, OWNER, model_id, True)

    library.delete_model(session, OWNER, model_id)

    assert session.scalars(select(StoredFile)).all() == []


def test_all_files_of_a_model_in_one_zip(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    large = bytes(range(256)) * 10_000

    with session_factory.begin() as session:
        model_id = add_with_file(session, 'Comb "7"', large, b"small", file="comb.stl")
        empty = add_with_file(session, "Nothing")

    answer = client.get(f"/api/v1/library/models/{model_id}/download")

    with zipfile.ZipFile(io.BytesIO(answer.content)) as archive:
        assert archive.testzip() is None
        files = {name: archive.read(name) for name in archive.namelist()}

    assert files == {"comb.stl": large, "comb (2).stl": b"small"}
    assert answer.headers["cache-control"] == "private, no-store"
    assert "attachment" in answer.headers["content-disposition"]
    assert ".zip" in answer.headers["content-disposition"]

    nothing = client.get(f"/api/v1/library/models/{empty}/download")
    unknown = client.get(
        f"/api/v1/library/models/{model_id}/download", params={"file_id": str(uuid4())}
    )
    assert (nothing.status_code, nothing.json()["code"]) == (404, "no_files")
    assert unknown.status_code == 404
