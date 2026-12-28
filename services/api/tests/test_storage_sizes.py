"""A size that isn't known is never shown as 0, nor as the size of the part that is known."""

import os
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from filamentry.core.clock import utc_now
from filamentry.core.settings import get_settings
from filamentry.storage.folders import total_size
from filamentry.storage.usage import count_everything
from tests.test_storage_support import (
    OWN_MARK,
    Factory,
    add_model,
    backups_dir,
    own_mark,
    write_backup,
    write_good_backup,
)

__all__ = ["backups_dir", "own_mark"]


def _make_unreadable(monkeypatch: pytest.MonkeyPatch, folder: Path) -> None:
    """Rights alone don't do it: the tests may run as root."""
    scan = os.scandir

    def refuse(path: Any) -> Any:
        if Path(path) == folder:
            raise PermissionError

        return scan(path)

    monkeypatch.setattr(os, "scandir", refuse)


def _sizes(client: TestClient) -> tuple[dict[str, int | None], str | None]:
    answer = client.get("/api/v1/storage").json()

    return {row["kind"]: row["size_bytes"] for row in answer["rows"]}, answer["counted_at"]


def test_a_folder_with_an_unreadable_part_has_no_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed = tmp_path / "closed"
    closed.mkdir()
    (tmp_path / "file").write_bytes(b"12345")

    assert total_size(tmp_path) == 5
    assert total_size(tmp_path / "missing") == 0

    _make_unreadable(monkeypatch, closed)

    with pytest.raises(PermissionError):
        total_size(tmp_path)


def test_the_closed_folder_of_a_disk_does_not_hide_the_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed = tmp_path / "lost+found"
    closed.mkdir()
    (tmp_path / "file").write_bytes(b"12345")
    _make_unreadable(monkeypatch, closed)

    assert total_size(tmp_path) == 5


@pytest.mark.postgres
def test_a_row_that_cannot_be_read_is_unknown_until_it_can(
    client: TestClient, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_model(session_factory, content=b"12345")
    count_everything(session_factory)
    [closed] = [path for path in get_settings().originals_dir.iterdir() if len(path.name) == 2]

    with monkeypatch.context() as unreadable:
        _make_unreadable(unreadable, closed)
        count_everything(session_factory)

    sizes, counted_at = _sizes(client)
    assert (sizes["originals"], sizes["previews"], counted_at) == (None, 2000, None)

    count_everything(session_factory)

    sizes, counted_at = _sizes(client)
    assert sizes["originals"] == 5
    assert counted_at is not None


@pytest.mark.postgres
def test_the_empty_count_is_unknown_after_adding_originals_until_the_next_count(
    client: TestClient, session_factory: Factory
) -> None:
    count_everything(session_factory)
    assert _sizes(client)[0]["originals"] == 0

    add_model(session_factory, content=b"12345")
    assert _sizes(client)[0]["originals"] is None

    count_everything(session_factory)
    assert _sizes(client)[0]["originals"] == 5


@pytest.mark.postgres
def test_originals_on_a_share_that_is_not_connected_are_not_0(
    client: TestClient, session_factory: Factory
) -> None:
    add_model(session_factory)
    originals = get_settings().originals_dir
    originals.rename(originals.with_name("away"))
    originals.mkdir()

    count_everything(session_factory)

    assert _sizes(client)[0]["originals"] is None


@pytest.mark.postgres
@pytest.mark.usefixtures("own_mark")
def test_a_good_backup_without_a_size_makes_the_sum_unknown(
    client: TestClient, backups_dir: Path
) -> None:
    now = utc_now()
    write_good_backup(backups_dir, "2026-01-14-0300", now - timedelta(days=1))
    write_backup(
        backups_dir,
        "2026-01-15-0300",
        state="good",
        at=(now - timedelta(hours=5)).isoformat(),
        entries=0,
        originals=0,
        mark=OWN_MARK,
    )

    backups = client.get("/api/v1/storage").json()["backups"]

    assert (backups["good_count"], backups["good_size_bytes"]) == (2, None)
    assert backups["last_good"]["size_bytes"] is None
    assert [choice["size_bytes"] for choice in backups["choices"]] == [None, 5_000_000]
