"""Bytes go when nothing needs them, and only then: replaced files, discarded copies, old forms."""

import io
import threading
from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import update

from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.imports import discarding, shape_matches
from filamentry.imports.contracts import ImportStatus
from filamentry.imports.contracts_adding import ShapeMatch
from filamentry.imports.models import ImportRecord, ModelDraft
from filamentry.imports.parsing import reader
from filamentry.imports.parsing.types import ParsedFile, ParsedObject, ParseRefused
from filamentry.library import service as library
from tests.test_imports_drafts_rules import one_part
from tests.test_imports_drafts_support import API, Incoming, fake_reader, incoming
from tests.test_library_parts import wait_until_blocked

__all__ = ["fake_reader", "incoming"]
pytestmark = pytest.mark.postgres


def _replace(incoming: Incoming, import_id: str, name: str, parsed: ParsedFile | None) -> None:
    url = f"{API}/uploads/files/{import_id}/replacement"
    answer = incoming.send(name, parsed, url=url)
    assert answer.status_code == 200, answer.text


def _discard(incoming: Incoming, import_id: str) -> None:
    """Discarded, and its undo has passed."""
    incoming.client.post(f"{API}/files/discard", json={"ids": [import_id]}, headers=incoming.key())

    with unit_of_work(incoming.factory) as session:
        session.execute(
            update(ImportRecord)
            .where(ImportRecord.id == UUID(import_id))
            .values(gone_at=utc_now() - timedelta(minutes=1))
        )

    discarding.clean_up(incoming.factory)


# --- Replacing a file -----------------------------------------------------------------------------


def test_undoing_a_replacement_removes_the_replacement(incoming: Incoming) -> None:
    page = incoming.one("hinge.stl", one_part("s1"))
    _replace(incoming, page["id"], "b.stl", one_part("s2"))
    incoming.read()
    undone = incoming.client.post(
        f"{API}/files/{page['id']}/undo-replacement", headers=incoming.key()
    )

    assert undone.status_code == 200, undone.text
    assert incoming.stored_files() == 1
    incoming.read()
    page = incoming.get(page["id"])
    assert (page["file_name"], page["status"]) == ("hinge.stl", "ready")
    incoming.added(page)


def test_only_the_last_of_two_replacements_can_come_back(incoming: Incoming) -> None:
    page = incoming.one("hinge.stl", one_part("s1"))
    _replace(incoming, page["id"], "b.stl", one_part("s2"))
    _replace(incoming, page["id"], "c.stl", one_part("s3"))

    assert incoming.stored_files() == 2


def test_a_late_failure_says_nothing_about_the_next_file(
    incoming: Incoming, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first file is replaced while it is read, and then turns out to be damaged."""
    sent = incoming.send("hinge.stl", one_part("s1")).json()
    read = reader.read_file

    def replaced_meanwhile(*args: Any, **kwargs: Any) -> ParsedFile:
        monkeypatch.setattr(reader, "read_file", read)
        _replace(incoming, sent["id"], "b.stl", one_part("s2"))

        raise ParseRefused("damaged_mesh", "The model is damaged.")

    monkeypatch.setattr(reader, "read_file", replaced_meanwhile)
    incoming.read()
    page = incoming.get(sent["id"])

    assert (page["file_name"], page["status"]) == ("b.stl", "ready")


# --- A file that comes in while its bytes are removed ---------------------------------------------


@pytest.mark.parametrize(
    ("is_discarded", "status"), [(False, ImportStatus.DUPLICATE), (True, ImportStatus.QUEUED)]
)
def test_a_discarded_file_is_no_first_copy_for_the_old_upload(
    incoming: Incoming, is_discarded: bool, status: ImportStatus
) -> None:
    """Its undo can still be open. Its bytes then stay for the new import."""
    page = incoming.one("hinge.stl", one_part("s1"))
    content = incoming.contents["hinge.stl"]

    if is_discarded:
        answer = incoming.client.post(
            f"{API}/files/discard", json={"ids": [page["id"]]}, headers=incoming.key()
        )
        assert answer.status_code == 200, answer.text

    sent = incoming.client.post(
        f"{API}/uploads",
        files={"files": ("hinge.stl", io.BytesIO(content))},
        headers=incoming.key(),
    )
    assert sent.status_code == 201, sent.text
    record = incoming.record(sent.json()["records"][0]["id"])

    assert record.status == status
    assert record.duplicate_of_id == (None if is_discarded else UUID(page["id"]))


def test_the_old_upload_keeps_bytes_that_are_being_removed(incoming: Incoming) -> None:
    """It has no hold on its file, and is stored while the clean-up waits for it."""
    page = incoming.one("hinge.stl", one_part("s1"))
    content = incoming.contents["hinge.stl"]
    _replace(incoming, page["id"], "b.stl", one_part("s2"))
    incoming.read()

    with unit_of_work(incoming.factory) as session:
        record = session.get_one(ImportRecord, UUID(page["id"]))
        earlier = utc_now() - timedelta(minutes=1)
        record.replaced_file = {**(record.replaced_file or {}), "at": earlier.isoformat()}
        first_id = UUID(record.replaced_file["stored_file_id"])

    clean_up = threading.Thread(target=lambda: discarding.clean_up(incoming.factory))

    with unit_of_work(incoming.factory) as session:
        stored = library.store_file(session, io.BytesIO(content))
        session.add(_without_a_hold(stored.id))
        session.flush()
        clean_up.start()
        wait_until_blocked(incoming.factory)

    clean_up.join(timeout=30)
    assert stored.id == first_id
    assert incoming.stored_files() == 2


def _without_a_hold(stored_file_id: UUID) -> ImportRecord:
    return ImportRecord(
        batch_id=uuid4(),
        source="watched",
        file_name="hinge.stl",
        stored_file_id=stored_file_id,
        size_bytes=10,
        role="model",
        status=ImportStatus.QUEUED,
        target_kind="new_model",
    )


# --- A shape whose noted file is gone -------------------------------------------------------------


def _hook(shape: str) -> ParsedFile:
    entry = ParsedObject(
        key="hook",
        name="hook",
        fingerprint=shape,
        size_x=Decimal(30),
        size_y=Decimal(20),
        size_z=Decimal(5),
        triangle_count=12,
    )

    return one_part(shape, "hook").model_copy(update={"objects": (entry,)})


def test_a_discarded_copy_takes_no_known_shape_along(
    incoming: Incoming, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        reader, "compare_shapes", lambda shape, others, **_: [ShapeMatch.SAME for _ in others]
    )
    model_id = incoming.new_model("hook.3mf", _hook("fp-1"))
    copy = incoming.one("copy.3mf", _hook("fp-1"))
    _discard(incoming, copy["id"])
    question = incoming.one("another.3mf", _hook("fp-2"))["next_question"]

    assert question["code"] == "same_shape"
    assert question["suggested"]["model_id"] == model_id


def test_a_shape_that_no_file_holds_is_not_compared(incoming: Incoming) -> None:
    only = incoming.one("hook.3mf", _hook("fp-1"))
    _discard(incoming, only["id"])

    with incoming.factory() as session:
        assert shape_matches.candidates(session, _hook("fp-2"), uuid4()) == {}


# --- Files of the page of a model -----------------------------------------------------------------


def test_a_file_of_a_model_page_never_shows_up_in_all_imports(incoming: Incoming) -> None:
    model_id = incoming.new_model("hook.3mf", one_part())
    draft = incoming.client.post(
        f"{API}/model-drafts",
        json={"model_id": model_id, "purpose": "files"},
        headers=incoming.key(),
    ).json()
    url = f"{API}/model-drafts/{draft['id']}"
    incoming.send("notes.pdf", url=f"{API}/uploads/model-drafts/{draft['id']}")
    draft = incoming.client.get(url).json()
    saved = incoming.client.post(
        f"{url}/save",
        json={"version": draft["version"], "outcome_key": draft["outcome_key"]},
        headers=incoming.key(),
    )
    assert saved.status_code == 200, saved.text
    assert incoming.client.get(f"{API}/files").json()["total"] == 1

    with unit_of_work(incoming.factory) as session:
        session.execute(update(ModelDraft).values(updated_at=utc_now() - timedelta(hours=25)))

    for _ in range(2):
        discarding.clean_up(incoming.factory)
        assert incoming.client.get(f"{API}/files").json()["total"] == 1

    # It goes with its model.
    incoming.client.post(
        "/api/v1/catalogue/archive",
        json={"model_ids": [model_id], "archived": True},
        headers=incoming.key(),
    )
    deleted = incoming.client.delete(f"/api/v1/catalogue/models/{model_id}", headers=incoming.key())
    assert deleted.status_code == 200, deleted.text
    assert (incoming.model_drafts(), incoming.stored_files()) == (0, 0)


# --- 90 days --------------------------------------------------------------------------------------


def test_an_import_that_is_added_at_the_last_moment_stays(incoming: Incoming) -> None:
    """The clean-up picked it already, and then waits for the owner who adds it."""
    page = incoming.one("hook.3mf", one_part())

    with unit_of_work(incoming.factory) as session:
        session.execute(update(ImportRecord).values(updated_at=utc_now() - timedelta(days=91)))

    clean_up = threading.Thread(target=lambda: discarding.clean_up(incoming.factory))

    with unit_of_work(incoming.factory) as session:
        record = session.get_one(ImportRecord, UUID(page["id"]), with_for_update=True)
        clean_up.start()
        wait_until_blocked(incoming.factory)
        record.status = ImportStatus.DONE

    clean_up.join(timeout=30)
    after = incoming.record(page["id"])
    assert (after.status, after.gone_at) == ("done", None)
