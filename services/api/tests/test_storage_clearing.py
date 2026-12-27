"""Clearing frees only what can be made again (C14)."""

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from filamentry.activity.contracts import OWNER
from filamentry.ai.models import DetectionReport, DetectionSample
from filamentry.alerts import pictures as alert_pictures
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import (
    AlertCategory,
    AlertPicture,
    AlertPictureOrigin,
    AlertSignal,
    CameraProblem,
    Severity,
)
from filamentry.alerts.models import Incident
from filamentry.core import errors
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.core.ids import new_id
from filamentry.core.jobs import Job, JobStatus
from filamentry.core.settings import get_settings
from filamentry.storage import borrowed, clearing, folders, history
from filamentry.storage.jobs import make_previews_again
from filamentry.storage.usage import count_everything
from tests.test_storage_support import (
    MB,
    Factory,
    SetFree,
    add_model,
    contents_of,
    database_without_room,
    sentences_of,
    set_free,
)

__all__ = ["set_free"]

pytestmark = pytest.mark.postgres

PREVIEWS = "/api/v1/storage/previews/clear"
CACHE = "/api/v1/storage/cache/clear"


def _write(root: Path, relative: str, content: bytes = b"synthetic") -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)

    return path


def _queued_drawings(factory: Factory) -> list[str]:
    with factory() as session:
        jobs = session.scalars(
            select(Job).where(Job.kind == "imports.pictures", Job.status == JobStatus.QUEUED)
        )

        return [job.payload["stored_file_id"] for job in jobs]


def test_cleared_previews_come_back_and_nothing_else_changes(
    client: TestClient, session_factory: Factory
) -> None:
    stored_file_id = add_model(session_factory)
    _write(get_settings().pictures_dir, "prints/one/picture")
    kept = [get_settings().originals_dir, get_settings().pictures_dir]
    before = [contents_of(folder) for folder in kept]

    cleared = client.post(PREVIEWS, headers={"Idempotency-Key": "clear-once"})
    repeated = client.post(PREVIEWS, headers={"Idempotency-Key": "clear-once"})

    assert cleared.json() == {"freed_bytes": 2000, "has_room_for_previews": True}
    assert repeated.json() == cleared.json()
    assert [contents_of(folder) for folder in kept] == before
    assert all(before)
    assert contents_of(get_settings().derived_dir) == {}
    assert _queued_drawings(session_factory) == [str(stored_file_id)]
    assert len(sentences_of(session_factory, "storage.cleared")) == 1

    # Until the picture is there, the page hears that it is on its way.
    shown = client.get(f"/api/v1/library/files/{stored_file_id}/thumbnail")
    assert shown.json()["code"] == "preview_not_ready"


def test_a_file_that_is_being_read_keeps_its_working_folder(client: TestClient) -> None:
    derived = get_settings().derived_dir
    being_read = _write(derived, "imports/one/.reading-abc/preview.glb")
    left_behind = _write(derived, "imports/two/.reading-old/preview.glb")
    os.utime(left_behind.parent, (0, 0))

    client.post(PREVIEWS)

    assert being_read.exists()
    assert not left_behind.exists()


def test_the_cache_keeps_the_camera_pictures_that_are_in_use(
    client: TestClient, session_factory: Factory
) -> None:
    cache = get_settings().cache_dir
    _write(cache, "drafts/old", b"x" * 500)
    _write(cache, "camera/printer/newest")
    # Not moved to its own folder yet, for example because that disk was full.
    _write(cache, "ai/evidence/of-an-alert.jpg")

    cleared = client.post(CACHE).json()

    assert cleared["freed_bytes"] == 500
    assert sorted(contents_of(cache)) == ["ai/evidence/of-an-alert.jpg", "camera/printer/newest"]
    assert len(sentences_of(session_factory, "storage.cleared")) == 1


def test_a_link_out_of_the_cache_is_removed_and_never_followed(client: TestClient) -> None:
    original = _write(get_settings().originals_dir, "ab/original")
    cache = get_settings().cache_dir
    (cache / "file").symlink_to(original)
    (cache / "folder").symlink_to(get_settings().originals_dir)

    client.post(CACHE)

    assert list(cache.iterdir()) == []
    assert original.read_bytes() == b"synthetic"


@pytest.mark.parametrize("shared", ["originals", "pictures", "", "originals/inside"])
def test_a_cache_that_shares_a_folder_with_originals_is_never_cleared(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shared: str
) -> None:
    kept = _write(tmp_path, "originals/ab/original")
    (tmp_path / "originals/inside").mkdir()
    link = tmp_path / "linked-cache"
    link.symlink_to(tmp_path / shared)
    monkeypatch.setenv("FILAMENTRY_CACHE_DIR", str(link))
    get_settings.cache_clear()

    refused = client.post(CACHE)

    assert (refused.status_code, refused.json()["code"]) == (409, "folder_shared")
    assert kept.exists()


def test_a_folder_that_cannot_be_written_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    _write(get_settings().cache_dir, "old")

    def no_rights(_: Path) -> None:
        raise PermissionError

    monkeypatch.setattr(Path, "unlink", no_rights)

    with pytest.raises(ConflictError) as refusal:
        clearing.delete_cache_files()

    assert refusal.value.code == folders.NOT_WRITABLE


def test_clearing_works_while_the_database_has_no_room(
    client: TestClient, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(get_settings().cache_dir, "old", b"x" * 700)

    with monkeypatch.context() as full:
        full.setattr(history, "cleared", database_without_room)
        cleared = client.post(CACHE)

    assert (cleared.status_code, cleared.json()["freed_bytes"]) == (200, 700)
    assert contents_of(get_settings().cache_dir) == {}
    assert sentences_of(session_factory, "storage.cleared") == []
    errors.database_disk_is_full.clear()


def test_the_room_that_clearing_made_is_used_to_write_it_down(
    client: TestClient, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(get_settings().cache_dir, "old", b"x" * 700)
    write = history.cleared
    tries: list[int] = []

    def full_at_first(*arguments: object) -> None:
        tries.append(1)

        if len(tries) == 1:
            database_without_room()

        write(*arguments)  # type: ignore[arg-type]

    monkeypatch.setattr(history, "cleared", full_at_first)

    assert client.post(CACHE).json()["freed_bytes"] == 700
    assert len(sentences_of(session_factory, "storage.cleared")) == 1
    errors.database_disk_is_full.clear()


def test_previews_wait_for_room(
    client: TestClient, session_factory: Factory, set_free: SetFree
) -> None:
    stored_file_id = add_model(session_factory)
    set_free(900 * MB)

    assert client.post(PREVIEWS).json()["has_room_for_previews"] is False
    assert _queued_drawings(session_factory) == []

    set_free(2000 * MB)
    make_previews_again(session_factory)
    make_previews_again(session_factory)
    assert _queued_drawings(session_factory) == [str(stored_file_id)]


def test_only_lost_previews_are_made_again(session_factory: Factory) -> None:
    add_model(session_factory, "Whole", content=b"one")
    lost = add_model(session_factory, "Lost", content=b"two")
    (get_settings().derived_dir / f"imports/{lost}/preview.glb").unlink()

    make_previews_again(session_factory)

    assert _queued_drawings(session_factory) == [str(lost)]


def test_sizes_are_those_of_the_kinds_of_files(
    client: TestClient, session_factory: Factory
) -> None:
    before = client.get("/api/v1/storage").json()
    assert {row["size_bytes"] for row in before["rows"]} == {None}
    assert before["counted_at"] is None

    add_model(session_factory, content=b"12345")
    _write(get_settings().cache_dir, "drafts/one", b"x" * 30)
    # A recent camera picture that no alert uses.
    _write(get_settings().pictures_dir, f"ai/evidence/{new_id()}.jpg", b"x" * 4)

    count_everything(session_factory)
    rows = {row["kind"]: row["size_bytes"] for row in client.get("/api/v1/storage").json()["rows"]}

    assert rows.pop("database") > 0
    assert rows == {"originals": 5, "previews": 2000, "pictures": 0, "cache": 34}


def test_a_picture_of_an_alert_is_no_cache(session_factory: Factory) -> None:
    of_alert, unused = new_id(), new_id()

    with session_factory() as session, session.begin():
        for slot, sample_id in enumerate((of_alert, unused)):
            session.add(
                DetectionSample(
                    id=sample_id,
                    attempt_id=new_id(),
                    printer_id=new_id(),
                    slot=slot,
                    sampled_at=utc_now(),
                    status="checked",
                    evidence_path=f"ai/evidence/{sample_id}.jpg",
                    findings={},
                    sample_output=True,
                    simulated=True,
                )
            )

        session.add(
            DetectionReport(
                attempt_id=new_id(),
                kind="loose_strands",
                incident_id=new_id(),
                sample_ids=[str(of_alert)],
            )
        )

    with session_factory() as session:
        assert borrowed.alert_and_trial_pictures(session) == {f"ai/evidence/{of_alert}.jpg"}


def test_the_copy_of_an_alert_is_kept_until_it_goes(session_factory: Factory) -> None:
    with session_factory.begin() as session:
        reported = alerts.report(
            session,
            AlertSignal(
                finding_key="strands",
                incident_key="strands",
                category=AlertCategory.VISUAL_FAILURE,
                severity=Severity.WARNING,
                title="",
                detail="",
                observed_at=utc_now(),
                problem=CameraProblem.LOOSE_STRANDS,
                picture=AlertPicture(
                    data=b"synthetic",
                    media_type="image/png",
                    taken_at=utc_now(),
                    origin=AlertPictureOrigin.OWN_PRINTER,
                    score=0.8,
                ),
            ),
        )

    with session_factory.begin() as session:
        [path] = borrowed.alert_and_trial_pictures(session)
        assert path.startswith(f"alerts/{reported.incident_id}/")
        incident = session.get_one(Incident, reported.incident_id, with_for_update=True)
        alert_pictures.delete_all(session, OWNER, incident)

    with session_factory() as session:
        assert borrowed.alert_and_trial_pictures(session) == set()
