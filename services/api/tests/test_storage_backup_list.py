"""What the page knows about backups (C30, C49, C53, C56)."""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, make_url, text

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityEvent
from filamentry.core.clock import utc_now
from filamentry.core.settings import get_settings
from filamentry.storage import borrowed, history, server_steps
from filamentry.storage.contracts import BackupProblem, RestoreProblem
from filamentry.storage.models import Restore
from filamentry.storage.restores import note_stopped
from tests.test_storage_support import (
    Factory,
    add_model,
    backups_dir,
    own_mark,
    write_backup,
    write_good_backup,
)

__all__ = ["backups_dir", "own_mark"]

pytestmark = [pytest.mark.postgres, pytest.mark.usefixtures("own_mark")]

NOW = utc_now()
TODAY = NOW - timedelta(hours=5)
YESTERDAY = NOW - timedelta(days=1, hours=5)


def _read(client: TestClient) -> tuple[dict[str, Any], dict[str, bool | None]]:
    """The part about backups, and per row whether something newer came."""
    answer = client.get("/api/v1/storage").json()

    return answer["backups"], {row["kind"]: row["has_newer_changes"] for row in answer["rows"]}


def _record(factory: Factory, action: str, occurred_at: datetime | None = None) -> None:
    with factory() as session, session.begin():
        activity.record(
            session,
            ActivityEvent(OWNER, action, "storage", None, summary="Tried", occurred_at=occurred_at),
        )


def _count(factory: Factory) -> int:
    with factory() as session:
        return activity.count_entries(session, without_actions=history.NOT_A_CHANGE)


def _note_restored(factory: Factory, name: str, backup_at: datetime, ended_at: datetime) -> None:
    with factory() as session, session.begin():
        session.add(
            Restore(backup_name=name, backup_at=backup_at, ended_at=ended_at, outcome="restored")
        )


def test_without_a_backup_nothing_is_claimed(
    client: TestClient, session_factory: Factory, backups_dir: Path
) -> None:
    add_model(session_factory)
    backups_dir.rmdir()

    backups, newer = _read(client)

    assert (backups["good_count"], backups["last_try"], backups["last_good"]) == (0, None, None)
    assert backups["choices"] == []
    assert backups["own_models_since"] == 1
    assert set(newer.values()) == {None}


def test_a_new_model_makes_files_and_database_newer_than_the_backup(
    client: TestClient, session_factory: Factory, backups_dir: Path
) -> None:
    add_model(session_factory, "Before")

    entries = _count(session_factory)
    write_good_backup(backups_dir, "2026-01-15-0300", utc_now(), entries=entries, originals=1)

    for action in ("auth.signed_in", "auth.signed_out", "auth.failed", "backup.failed"):
        _record(session_factory, action)

    backups, newer = _read(client)
    assert newer["originals"] is newer["database"] is newer["pictures"] is False
    assert (backups["choices"][0]["changes_since"], backups["own_models_since"]) == (0, 0)

    add_model(session_factory, "After", content=b"other")

    backups, newer = _read(client)
    assert newer["originals"] is newer["database"] is True
    assert (newer["pictures"], newer["previews"], newer["cache"]) == (False, None, None)
    assert backups["own_models_since"] == 1


def test_entries_count_by_when_they_were_written_not_by_their_time(
    client: TestClient, session_factory: Factory, backups_dir: Path
) -> None:
    """The demo loaded today has entries of January, and a save can be under way at the start."""
    write_good_backup(backups_dir, "2026-01-15-0300", TODAY, entries=_count(session_factory))
    _record(session_factory, "spool.weighed", datetime(2026, 1, 15, tzinfo=UTC))

    backups, newer = _read(client)

    assert newer["database"] is True
    assert backups["choices"][0]["changes_since"] == 1


def test_a_backup_without_an_end_is_running_only_while_the_script_is(
    client: TestClient, backups_dir: Path
) -> None:
    write_backup(backups_dir, "2026-01-14-0300", state="running", at=YESTERDAY.isoformat())
    write_backup(backups_dir, "2026-01-15-0300", state="running", at=TODAY.isoformat())
    # Touched all the time by a script that runs.
    lock = backups_dir / ".lock"
    lock.touch()

    backups, _ = _read(client)
    assert backups["is_running"] is True
    assert backups["last_try"]["state"] == "running"

    killed_at = (NOW - timedelta(minutes=2)).timestamp()
    os.utime(lock, (killed_at, killed_at))

    backups, _ = _read(client)
    assert backups["is_running"] is False
    assert backups["last_try"]["state"] == "failed"
    assert backups["last_try"]["problem"] == BackupProblem.CUT_OFF
    assert backups["good_count"] == 0


@pytest.mark.parametrize(
    "content", ["", "[]", '{"format": 2, "state": "good"}', '{"format": 1, "state": "good"}']
)
def test_a_backup_that_cannot_say_how_it_went_is_never_good(
    client: TestClient, backups_dir: Path, content: str
) -> None:
    write_good_backup(backups_dir, "2026-01-14-0300", YESTERDAY)
    write_backup(backups_dir, "2026-01-15-0300")
    (backups_dir / "2026-01-15-0300/result.json").write_text(content)
    (backups_dir / "not-a-backup").mkdir()

    backups, _ = _read(client)

    assert backups["last_try"]["state"] == "failed"
    assert backups["last_good"]["name"] == "2026-01-14-0300"
    assert (backups["good_count"], backups["good_size_bytes"]) == (1, 5_000_000)


def test_the_safety_copy_is_listed_but_not_suggested(client: TestClient, backups_dir: Path) -> None:
    # Not from NOW: that is when the tests were collected, which can be more than an hour ago.
    write_good_backup(backups_dir, "2026-01-16-0800", utc_now() - timedelta(minutes=10))
    assert [choice["is_suggested"] for choice in _read(client)[0]["choices"]] == [True]

    write_good_backup(backups_dir, "2026-01-16-0300", TODAY)
    write_good_backup(backups_dir, "2026-01-15-0300", YESTERDAY)
    write_good_backup(backups_dir, "2026-01-14-0300", YESTERDAY - timedelta(days=1))

    choices = _read(client)[0]["choices"]

    assert [(choice["name"], choice["is_suggested"]) for choice in choices] == [
        ("2026-01-16-0800", False),
        ("2026-01-16-0300", True),
        ("2026-01-15-0300", False),
    ]


def test_backups_of_before_a_restore_belong_to_another_history(
    client: TestClient, session_factory: Factory, backups_dir: Path
) -> None:
    """Back up at 18:00, restore 03:00 at 18:05 (C53)."""
    restored_at = NOW - timedelta(minutes=30)
    write_good_backup(backups_dir, "2026-01-15-0300", TODAY)

    for minutes in (35, 40, 45):
        write_good_backup(
            backups_dir, f"2026-01-15-18{60 - minutes}", NOW - timedelta(minutes=minutes)
        )

    _note_restored(session_factory, "2026-01-15-0300", TODAY, restored_at)

    backups, newer = _read(client)
    left_behind = [choice for choice in backups["choices"] if choice["made_before_restore_at"]]
    assert {choice["whose"] for choice in left_behind} == {"before_restore"}
    assert backups["other_data_count"] == 0

    assert backups["last_good"]["name"] == "2026-01-15-0300"
    assert newer["database"] is False
    assert len(backups["choices"]) == 3
    assert len(left_behind) == 2
    assert {choice["changes_since"] for choice in left_behind} == {None}
    assert [choice["name"] for choice in backups["choices"] if choice["is_suggested"]] == [
        "2026-01-15-0300"
    ]

    _record(session_factory, "spool.weighed")
    assert _read(client)[1]["database"] is True

    # A backup of after the restore belongs to the present history again.
    write_good_backup(backups_dir, "2026-01-15-1900", NOW, entries=1)
    assert _read(client)[0]["last_good"]["name"] == "2026-01-15-1900"


def test_a_new_backup_that_was_put_back_is_no_safety_copy(
    client: TestClient, session_factory: Factory, backups_dir: Path
) -> None:
    write_good_backup(backups_dir, "2026-01-15-0300", YESTERDAY)
    made_at = utc_now() - timedelta(minutes=20)
    write_good_backup(backups_dir, "2026-01-16-0800", made_at)
    _note_restored(session_factory, "2026-01-16-0800", made_at, utc_now())

    choices = _read(client)[0]["choices"]

    assert [choice["is_suggested"] for choice in choices] == [True, False]


def test_a_stopped_restore_shows_until_the_next_backup(
    client: TestClient, session_factory: Factory, backups_dir: Path
) -> None:
    write_good_backup(backups_dir, "2026-01-15-0300", TODAY)

    with session_factory() as session, session.begin():
        note_stopped(session, "2026-01-15-0300", TODAY, RestoreProblem.FILE_DAMAGED)

    backups, newer = _read(client)
    assert backups["shows_stopped_restore"] is True
    assert backups["last_restore"]["problem"] == "file_damaged"
    assert newer["database"] is False

    write_backup(backups_dir, "2026-01-16-0300", state="failed", at=utc_now().isoformat())
    assert _read(client)[0]["shows_stopped_restore"] is False


def _fail_without_result(problem: BackupProblem, moment: str = "2026-01-15T02:00:00") -> None:
    assert server_steps.main(["backup-failed", moment, problem.value, "--no-result"]) == 0


@pytest.mark.parametrize(
    "problem",
    [BackupProblem.FILE_MISSING, BackupProblem.NO_FOLDER, BackupProblem.RESTORE_HALFWAY],
)
def test_a_backup_that_failed_without_a_folder_shows_as_the_last_try(
    client: TestClient, backups_dir: Path, problem: BackupProblem
) -> None:
    write_good_backup(backups_dir, "2026-01-15-0300", YESTERDAY)
    _fail_without_result(problem)

    backups, newer = _read(client)

    assert (backups["last_try"]["state"], backups["last_try"]["problem"]) == ("failed", problem)
    assert backups["last_good"]["name"] == "2026-01-15-0300"
    assert backups["good_count"] == 1
    assert newer["database"] is False

    write_good_backup(backups_dir, "2026-01-16-0300", utc_now())
    assert _read(client)[0]["last_try"]["state"] == "good"


def test_a_failure_that_left_an_empty_folder_keeps_its_reason(
    client: TestClient, backups_dir: Path
) -> None:
    (backups_dir / "2026-01-15-0300").mkdir()
    assert _read(client)[0]["last_try"]["problem"] == BackupProblem.CUT_OFF

    _fail_without_result(BackupProblem.NO_ROOM)
    assert _read(client)[0]["last_try"]["problem"] == BackupProblem.NO_ROOM


def test_a_failure_with_a_result_is_told_by_its_folder_only(
    client: TestClient, backups_dir: Path
) -> None:
    assert server_steps.main(["backup-failed", "2026-01-15-0300", "no_room"]) == 0

    assert _read(client)[0]["last_try"] is None


@pytest.mark.parametrize("suffix", ["_previous", "_restoring"])
def test_a_restore_that_was_stopped_halfway_shows_until_it_is_dealt_with(
    client: TestClient, backups_dir: Path, migrated_database_url: str, suffix: str
) -> None:
    server = create_engine(migrated_database_url, isolation_level="AUTOCOMMIT")
    name = f"{make_url(migrated_database_url).database}{suffix}"
    assert _read(client)[0]["is_restore_halfway"] is False

    with server.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))

        try:
            assert _read(client)[0]["is_restore_halfway"] is True

            # A restore that runs isn't halfway: it holds these databases itself.
            (backups_dir / ".lock").touch()
            assert _read(client)[0]["is_restore_halfway"] is False
        finally:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))

    server.dispose()


def _close(monkeypatch: pytest.MonkeyPatch, method: str, closed: Path) -> None:
    """As a folder without rights. Those don't stop root, which the checks run as."""
    original = getattr(Path, method)

    def refuse(path: Path, *arguments: object, **options: object) -> object:
        if path == closed:
            raise PermissionError(closed)

        return original(path, *arguments, **options)

    monkeypatch.setattr(Path, method, refuse)


def test_a_closed_folder_is_not_an_empty_one(
    client: TestClient, backups_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _read(client)[0]["can_read_folder"] is True

    _close(monkeypatch, "iterdir", backups_dir)

    assert _read(client)[0]["can_read_folder"] is False


def test_a_picture_that_cannot_be_read_makes_newer_changes_unknown(
    client: TestClient, backups_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_good_backup(backups_dir, "2026-01-15-0300", TODAY)
    trials = get_settings().pictures_dir / "trials"
    trials.mkdir(parents=True)
    (trials / "one.jpg").write_bytes(b"picture")
    monkeypatch.setattr(
        borrowed, "alert_and_trial_pictures", lambda _: {"trials/one.jpg", "gone/two.jpg"}
    )
    assert _read(client)[1]["pictures"] is True

    _close(monkeypatch, "stat", trials / "one.jpg")

    assert _read(client)[1]["pictures"] is None


def test_the_answer_holds_no_folder_of_the_server(client: TestClient, backups_dir: Path) -> None:
    write_good_backup(backups_dir, "2026-01-15-0300", TODAY)

    assert str(backups_dir.parent) not in client.get("/api/v1/storage").text
