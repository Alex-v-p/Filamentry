"""Little room, no room and files out of reach (C32)."""

import errno
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import UploadFile

from filamentry.core import errors
from filamentry.core.disk import DiskFullError, SpaceFor, has_space, require_space
from filamentry.core.settings import get_settings
from filamentry.library import storage as library_files
from filamentry.storage import health
from tests.test_storage_support import (
    MB,
    Factory,
    SetFree,
    add_model,
    database_without_room,
    set_free,
)

__all__ = ["set_free"]

STATE = "/api/v1/storage/state"


@pytest.fixture(autouse=True)
def database_has_room() -> None:
    errors.database_disk_is_full.clear()


@pytest.mark.parametrize(
    ("free", "files", "previews"),
    [(99 * MB, False, False), (100 * MB, True, False), (999 * MB, True, False), (1000 * MB,) * 3],
)
def test_previews_stop_before_files_do(
    set_free: SetFree, free: int, files: object, previews: object
) -> None:
    set_free(free)

    assert has_space(SpaceFor.FILES) is bool(files)
    assert has_space(SpaceFor.PREVIEWS) is bool(previews)


def test_too_little_room_is_a_refusal(set_free: SetFree) -> None:
    set_free(99 * MB)

    with pytest.raises(DiskFullError) as refusal:
        require_space()

    assert refusal.value.code == "disk_full"


@pytest.mark.postgres
def test_with_60_mb_free_only_new_files_are_refused(client: TestClient, set_free: SetFree) -> None:
    set_free(60 * MB)

    upload = client.post(
        "/api/v1/imports/uploads", files={"files": ("guard.stl", b"solid guard\nendsolid")}
    )
    spool = client.post(
        "/api/v1/spools",
        json={
            "label": "White",
            "material": "PLA",
            "colour_name": "White",
            "colour_hex": "#FFFFFF",
            "reading": {"gross_g": "800", "tare_g": "200", "measured_at": "2026-01-15T10:00:00Z"},
        },
    )
    weighed = client.post(
        f"/api/v1/filament/spools/{spool.json()['id']}/weigh-ins", json={"gross_g": "700"}
    )
    state = client.get(STATE).json()

    assert (upload.status_code, upload.json()["code"]) == (409, "disk_full")
    assert upload.json()["about_key"] is True
    assert (spool.status_code, weighed.status_code) == (201, 201)
    assert (state["has_room_for_files"], state["can_save"]) == (False, True)
    assert state["free_bytes"] == 60 * MB
    assert library_files.holds_no_originals()


@pytest.mark.postgres
def test_a_disk_that_fills_up_on_the_way_is_the_same_refusal(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(_: Path) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(library_files, "_sync_folder", full)

    upload = client.post("/api/v1/imports/uploads", files={"files": ("guard.stl", b"solid")})

    assert (upload.status_code, upload.json()["code"]) == (409, "disk_full")


@pytest.mark.postgres
def test_no_room_while_the_upload_comes_in_is_the_same_refusal(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def full(_: UploadFile, data: bytes) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(UploadFile, "write", full)

    upload = client.post("/api/v1/imports/uploads", files={"files": ("guard.stl", b"solid")})

    assert (upload.status_code, upload.json()["code"]) == (409, "disk_full")
    assert library_files.holds_no_originals()


@pytest.mark.postgres
def test_a_database_without_room_refuses_every_save_until_it_has_some(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as full:
        full.setattr("filamentry.core.idempotency.fingerprint", database_without_room)
        refused = client.post("/api/v1/library/models", json={"name": "Guard"})

    assert (refused.status_code, refused.json()["code"]) == (409, "disk_full")
    assert errors.database_disk_is_full.is_set()

    # The next look tries it, and finds that there is room.
    assert client.get(STATE).json()["can_save"] is True
    assert not errors.database_disk_is_full.is_set()
    assert client.post("/api/v1/library/models", json={"name": "Guard"}).status_code == 201


@pytest.mark.postgres
def test_files_out_of_reach_are_told_from_an_empty_library(
    client: TestClient, session_factory: Factory
) -> None:
    assert client.get(STATE).json()["can_reach_files"] is True

    add_model(session_factory)
    originals = get_settings().originals_dir
    originals.rename(originals.with_name("away"))
    # As when a share isn't connected: the folder is there, with nothing in it.
    originals.mkdir()
    health.watch(session_factory)
    first = client.get(STATE).json()
    health.watch(session_factory)
    second = client.get(STATE).json()

    assert first["can_reach_files"] is False
    assert first["files_lost_at"] is not None
    assert first["files_lost_at"] == second["files_lost_at"]

    originals.rmdir()
    originals.with_name("away").rename(originals)
    health.watch(session_factory)
    back = client.get(STATE).json()
    assert (back["can_reach_files"], back["files_lost_at"]) == (True, None)


@pytest.mark.postgres
def test_adding_a_file_says_that_the_files_are_out_of_reach(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(library_files, "can_reach_originals", lambda: False)

    upload = client.post("/api/v1/imports/uploads", files={"files": ("guard.stl", b"solid")})

    assert (upload.status_code, upload.json()["code"]) == (503, "files_unreachable")
