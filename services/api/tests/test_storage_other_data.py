"""Backups that hold other data than Filamentry has now (C53, C60, C61)."""

import os
import subprocess
import sys
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, make_url, text

from filamentry.activity import service as activity
from filamentry.activity.contracts import APP, OWNER, ActivityEvent, Actor
from filamentry.auth.models import CREDENTIAL_ID, Credential
from filamentry.core.clock import utc_now
from filamentry.core.database import get_engine
from filamentry.core.settings import get_settings
from filamentry.storage import backup_copy, server_steps
from filamentry.storage.models import DataMark, Restore
from filamentry.storage.restores import note_restored
from tests.conftest import API_ROOT
from tests.test_storage_support import (
    OTHER_MARK,
    OWN_MARK,
    Factory,
    add_model,
    backups_dir,
    own_mark,
    sentences_of,
    write_backup,
    write_good_backup,
)

__all__ = ["backups_dir", "own_mark"]

pytestmark = pytest.mark.postgres

with_own_mark = pytest.mark.usefixtures("own_mark")

NOW = utc_now()
TODAY = NOW - timedelta(hours=5)
YESTERDAY = NOW - timedelta(days=1, hours=5)
NAME = "2026-01-15-0300"


def _read(client: TestClient) -> dict[str, Any]:
    backups: dict[str, Any] = client.get("/api/v1/storage").json()["backups"]

    return backups


def _choices(client: TestClient) -> list[tuple[str, str, bool]]:
    return [
        (choice["name"], choice["whose"], choice["is_suggested"])
        for choice in _read(client)["choices"]
    ]


def _record(factory: Factory, actor: Actor = OWNER) -> None:
    with factory() as session, session.begin():
        activity.record(
            session, ActivityEvent(actor, "spool.weighed", "storage", None, summary="Tried")
        )


# --- The mark -------------------------------------------------------------------------------------


@pytest.fixture
def new_databases(migrated_database_url: str) -> Iterator[list[str]]:
    """Two empty ones, as before a first start."""
    url = make_url(migrated_database_url)
    names = [f"filamentry_test_{uuid4().hex[:12]}" for _ in range(2)]
    server = create_engine(url, isolation_level="AUTOCOMMIT")

    with server.connect() as connection:
        for name in names:
            connection.execute(text(f'CREATE DATABASE "{name}"'))

    yield [url.set(database=name).render_as_string(hide_password=False) for name in names]

    with server.connect() as connection:
        for name in names:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))

    server.dispose()


def _marks_in(url: str) -> list[UUID]:
    engine = create_engine(url)

    with engine.connect() as connection:
        marks = list(connection.scalars(text("SELECT mark FROM storage_data_mark")))

    engine.dispose()

    return marks


def test_two_first_starts_at_once_make_one_mark(new_databases: list[str]) -> None:
    first, second = new_databases
    # The second database has one start, to see that it gets another mark.
    starts = [
        subprocess.Popen(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=API_ROOT,
            env={**os.environ, "ALEMBIC_DATABASE_URL": url},
        )
        for url in (first, first, second)
    ]

    assert [start.wait(timeout=120) for start in starts] == [0, 0, 0]
    [mark] = _marks_in(first)
    [other] = _marks_in(second)
    assert mark != other


@with_own_mark
def test_a_backup_names_the_mark_of_its_own_snapshot(session_factory: Factory) -> None:
    with (
        get_engine().connect().execution_options(isolation_level="REPEATABLE READ") as connection,
        connection.begin(),
    ):
        connection.execute(text("SELECT 1 FROM storage_data_mark"))

        with session_factory() as session, session.begin():
            session.query(DataMark).update({DataMark.mark: UUID(OTHER_MARK)})

        facts = backup_copy.read_facts(connection)

    assert facts is not None
    assert facts.mark == OWN_MARK
    assert OWN_MARK not in repr(facts)

    lines = list(backup_copy.lines_of(facts))
    places = [[line.split()[0] for line in lines].index(key) for key in ("mark", "at")]
    assert places == sorted(places)


@with_own_mark
def test_the_page_never_gets_a_mark(client: TestClient, backups_dir: Path) -> None:
    write_good_backup(backups_dir, NAME, TODAY)
    write_good_backup(backups_dir, "2026-01-14-0300", YESTERDAY, mark=OTHER_MARK)

    answer = client.get("/api/v1/storage").text

    assert OWN_MARK not in answer
    assert OTHER_MARK not in answer


# --- Whose a backup is ----------------------------------------------------------------------------


@with_own_mark
@pytest.mark.parametrize("entries", [0, 50], ids=["fewer entries", "more entries"])
def test_a_backup_of_other_data_is_no_backup_of_this_data(
    client: TestClient, session_factory: Factory, backups_dir: Path, entries: int
) -> None:
    add_model(session_factory)
    _record(session_factory)
    write_good_backup(backups_dir, NAME, TODAY, entries=entries, mark=OTHER_MARK)

    answer = client.get("/api/v1/storage").json()
    backups = answer["backups"]
    [choice] = backups["choices"]

    assert (backups["good_count"], backups["other_data_count"]) == (1, 1)
    assert (backups["last_try"], backups["last_good"]) == (None, None)
    assert backups["own_models_since"] == 1
    assert {row["has_newer_changes"] for row in answer["rows"]} == {None}
    assert (choice["whose"], choice["changes_since"]) == ("other_data", None)
    assert choice["is_suggested"] is True
    assert sentences_of(session_factory, "backup.finished") == []


@with_own_mark
def test_the_same_mark_with_more_entries_is_of_a_server_that_went_on(
    client: TestClient, backups_dir: Path
) -> None:
    write_good_backup(backups_dir, NAME, TODAY, entries=50)

    assert _choices(client) == [(NAME, "other_data", True)]


@with_own_mark
def test_your_own_come_first_and_other_data_is_not_suggested(
    client: TestClient, backups_dir: Path
) -> None:
    write_good_backup(backups_dir, "2026-01-16-0300", TODAY, mark=OTHER_MARK)
    write_good_backup(backups_dir, "2026-01-15-0300", YESTERDAY, mark=OTHER_MARK)
    write_good_backup(backups_dir, "2026-01-14-0300", YESTERDAY - timedelta(days=1), mark=None)
    # The safety copy is the only one of this data.
    write_good_backup(backups_dir, "2026-01-13-0300", NOW - timedelta(minutes=5))

    assert _choices(client) == [
        ("2026-01-13-0300", "yours", True),
        ("2026-01-16-0300", "other_data", False),
        ("2026-01-15-0300", "other_data", False),
    ]
    assert _read(client)["other_data_count"] == 3
    assert _read(client)["last_good"]["name"] == "2026-01-13-0300"


@with_own_mark
def test_a_good_backup_without_a_mark_is_other_data_until_it_is_restored(
    client: TestClient, session_factory: Factory, backups_dir: Path
) -> None:
    write_good_backup(backups_dir, NAME, TODAY, mark=None)
    assert _choices(client) == [(NAME, "other_data", True)]
    assert _read(client)["last_good"] is None

    with session_factory() as session, session.begin():
        session.add(Restore(backup_name=NAME, backup_at=TODAY, ended_at=NOW, outcome="restored"))

    assert _choices(client) == [(NAME, "yours", True)]
    assert _read(client)["last_good"]["name"] == NAME


@with_own_mark
@pytest.mark.parametrize(("mark", "is_told"), [(None, True), (OWN_MARK, True), (OTHER_MARK, False)])
@pytest.mark.parametrize("state", ["failed", "running"])
def test_a_failure_is_only_left_out_when_it_is_of_other_data(
    client: TestClient, backups_dir: Path, mark: str | None, is_told: bool, state: str
) -> None:
    """Without a script that runs, "running" is a backup that was cut off."""
    write_backup(backups_dir, NAME, state=state, at=TODAY.isoformat(), mark=mark)

    last_try = _read(client)["last_try"]

    assert (last_try is not None) is is_told
    assert last_try is None or last_try["state"] == "failed"


@with_own_mark
def test_after_restoring_other_data_that_is_yours(
    client: TestClient, session_factory: Factory, backups_dir: Path
) -> None:
    write_good_backup(backups_dir, "2026-01-14-0300", YESTERDAY, mark=OTHER_MARK)
    write_good_backup(backups_dir, NAME, TODAY)

    # The mark comes back with the data.
    with session_factory() as session, session.begin():
        session.query(DataMark).update({DataMark.mark: UUID(OTHER_MARK)})
        note_restored(session, "2026-01-14-0300", YESTERDAY, replaces_other_data=True)

    assert _choices(client) == [("2026-01-14-0300", "yours", True), (NAME, "other_data", False)]
    [entry] = sentences_of(session_factory, "backup.restored")
    assert "It replaced other data. Every device was signed out." in entry
    assert "are not in it" not in entry


@with_own_mark
def test_from_before_a_restore_goes_before_more_entries(
    client: TestClient, session_factory: Factory, backups_dir: Path
) -> None:
    """Back up at 18:00 and restore 03:00 at 18:05: the one of 18:00 also has more entries."""
    write_good_backup(backups_dir, NAME, TODAY)
    write_good_backup(backups_dir, "2026-01-15-1800", NOW - timedelta(minutes=5), entries=50)

    with session_factory() as session, session.begin():
        session.add(Restore(backup_name=NAME, backup_at=TODAY, ended_at=NOW, outcome="restored"))

    assert _choices(client) == [
        ("2026-01-15-1800", "before_restore", False),
        (NAME, "yours", True),
    ]


@with_own_mark
def test_without_the_restored_backup_there_is_none_since_that_restore(
    client: TestClient, session_factory: Factory, backups_dir: Path
) -> None:
    """The one of 18:00 is left, and the one of 03:00 was removed after its restore (C64)."""
    add_model(session_factory)
    restored_at = NOW - timedelta(minutes=30)
    write_good_backup(backups_dir, "2026-01-15-1800", NOW - timedelta(minutes=35))
    # Beside it, other data changes nothing.
    write_good_backup(backups_dir, "2026-01-14-0300", YESTERDAY, mark=OTHER_MARK)
    assert _read(client)["none_since_restore_at"] is None

    with session_factory() as session, session.begin():
        session.add(
            Restore(backup_name=NAME, backup_at=TODAY, ended_at=restored_at, outcome="restored")
        )

    backups = _read(client)

    assert datetime.fromisoformat(backups["none_since_restore_at"]) == restored_at
    assert (backups["last_good"], backups["good_count"]) == (None, 2)
    assert backups["own_models_since"] == 1
    assert _choices(client) == [
        ("2026-01-15-1800", "before_restore", False),
        ("2026-01-14-0300", "other_data", False),
    ]

    # The next backup is one since then.
    write_good_backup(backups_dir, "2026-01-15-1900", NOW)
    assert _read(client)["none_since_restore_at"] is None


@with_own_mark
def test_other_data_alone_is_not_from_before_a_restore(
    client: TestClient, session_factory: Factory, backups_dir: Path
) -> None:
    write_good_backup(backups_dir, "2026-01-15-1800", NOW - timedelta(minutes=35), mark=OTHER_MARK)

    with session_factory() as session, session.begin():
        session.add(Restore(backup_name=NAME, backup_at=TODAY, ended_at=NOW, outcome="restored"))

    assert _read(client)["none_since_restore_at"] is None


# --- What scripts/restore asks --------------------------------------------------------------------


def _describe(
    capsys: pytest.CaptureFixture[str], at: datetime = TODAY, *mark: str
) -> dict[str, str]:
    assert server_steps.main(["describe", NAME, at.isoformat(), "0", *mark]) == 0
    lines = capsys.readouterr().out.splitlines()

    return {key: value for key, _, value in (line.partition(" ") for line in lines)}


@with_own_mark
def test_the_script_hears_whose_a_backup_is(
    session_factory: Factory, capsys: pytest.CaptureFixture[str]
) -> None:
    _record(session_factory)

    own = _describe(capsys, TODAY, "--mark", OWN_MARK)
    other = _describe(capsys, TODAY, "--mark", OTHER_MARK)
    without = _describe(capsys)

    assert (own["whose"], own["changes"], own["is_set_up"]) == ("yours", "1", "yes")
    assert (other["whose"], other["changes"]) == ("other_data", "unknown")
    assert without["whose"] == "other_data"


@with_own_mark
def test_a_backup_of_another_filamentry_with_fewer_entries_is_never_a_number_of_changes(
    client: TestClient,
    session_factory: Factory,
    backups_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """40 entries in it, 100 here and no own backup. What the script says: restore.test.mjs."""
    for _ in range(100):
        _record(session_factory)

    write_good_backup(backups_dir, NAME, TODAY, entries=40, mark=OTHER_MARK)

    arguments = ["describe", NAME, TODAY.isoformat(), "40", "--mark", OTHER_MARK]
    assert server_steps.main(arguments) == 0
    answer = capsys.readouterr().out.splitlines()

    assert "whose other_data" in answer
    assert "changes unknown" in answer
    assert "is_set_up yes" in answer

    [choice] = _read(client)["choices"]
    assert (choice["whose"], choice["changes_since"]) == ("other_data", None)


@pytest.fixture
def with_sign_in(own_mark: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FILAMENTRY_AUTH_ENABLED", "true")
    get_settings.cache_clear()


@pytest.mark.usefixtures("with_sign_in")
def test_a_new_server_is_not_set_up_until_there_is_something_to_lose(
    session_factory: Factory, capsys: pytest.CaptureFixture[str]
) -> None:
    # What the app and the printer did by themselves is nothing of the owner.
    _record(session_factory, APP)
    assert _describe(capsys)["is_set_up"] == "no"

    # Sign-in was turned off until now, so there is data and no password.
    _record(session_factory)
    assert _describe(capsys)["is_set_up"] == "yes"


@pytest.mark.usefixtures("with_sign_in")
def test_a_password_that_was_reset_is_no_new_server(
    session_factory: Factory, capsys: pytest.CaptureFixture[str]
) -> None:
    with session_factory() as session, session.begin():
        session.add(Credential(id=CREDENTIAL_ID, reset_at=NOW))

    assert _describe(capsys)["is_set_up"] == "yes"
