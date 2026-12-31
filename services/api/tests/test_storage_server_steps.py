"""The parts of the backup and restore scripts that run inside the app (C31, C44, A36, A29)."""

import hashlib
import io
import os
import tarfile
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import create_engine, func, make_url, select, text

from filamentry.auth import service as auth
from filamentry.auth.models import SignInSession
from filamentry.core.clock import utc_now
from filamentry.core.database import get_engine, unit_of_work
from filamentry.core.settings import get_settings
from filamentry.storage import backup_copy, borrowed, server_steps
from filamentry.storage.contracts import BackupProblem
from filamentry.storage.models import SINGLE_ROW, DataMark, Restore
from tests.conftest import API_ROOT
from tests.test_storage_support import (
    MB,
    OWN_MARK,
    Factory,
    SetFree,
    add_model,
    contents_of,
    sentences_of,
    set_free,
)

__all__ = ["set_free"]

AT = utc_now() - timedelta(hours=3)
NAME = "2026-01-15-0300"


def _write(root: Path, relative: str, content: bytes) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)

    return path


def archive_of(files: dict[str, bytes], *, claimed: dict[str, bytes] | None = None) -> io.BytesIO:
    """A backup as ``scripts/restore`` sends it. ``claimed``: what the list says instead."""
    listed = claimed or files
    checksums = "".join(
        f"{hashlib.sha256(content).hexdigest()}  {path}\n" for path, content in listed.items()
    )
    archive = io.BytesIO()

    with tarfile.open(fileobj=archive, mode="w") as tar:
        for path, content in {"checksums": checksums.encode(), **files}.items():
            member = tarfile.TarInfo(path)
            member.size = len(content)
            member.mtime = 1_000_000
            tar.addfile(member, io.BytesIO(content))

    archive.seek(0)

    return archive


def _original(content: bytes) -> str:
    sha256 = hashlib.sha256(content).hexdigest()

    return f"originals/{sha256[:2]}/{sha256}"


# --- Making a backup ------------------------------------------------------------------------------


@pytest.mark.postgres
def test_a_backup_names_the_files_of_its_own_snapshot(
    session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_model(session_factory, "Before", content=b"before")
    _write(get_settings().pictures_dir, "ai/trials/one/a.jpg", b"picture")
    _write(get_settings().pictures_dir, "ai/evidence/unused.jpg", b"no alert has it")
    monkeypatch.setattr(borrowed, "alert_and_trial_pictures", lambda _: {"ai/trials/one/a.jpg"})

    with (
        get_engine().connect().execution_options(isolation_level="REPEATABLE READ") as connection,
        connection.begin(),
    ):
        facts = backup_copy.read_facts(connection)
        # The picture is replaced while the backup copies.
        (get_settings().pictures_dir / "ai/trials/one/a.jpg").unlink()
        add_model(session_factory, "During", content=b"during")

        assert facts is not None
        assert [file.path for file in facts.files] == [
            _original(b"before"),
            "pictures/.backup/ai/trials/one/a.jpg",
        ]
        held = get_settings().pictures_dir / ".backup/ai/trials/one/a.jpg"
        assert held.read_bytes() == b"picture"
        assert facts.files[1].sha256 == hashlib.sha256(b"picture").hexdigest()
        assert facts.originals == 1

        # Another connection sees the same moment, as pg_dump does.
        with get_engine().connect() as copy, copy.begin():
            copy.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
            copy.execute(text(f"SET TRANSACTION SNAPSHOT '{facts.snapshot}'"))
            assert copy.scalar(text("SELECT count(*) FROM library_stored_files")) == 1

    backup_copy.let_go_of_pictures()
    assert not held.exists()


@pytest.mark.postgres
def test_a_backup_never_claims_a_file_that_is_gone(session_factory: Factory) -> None:
    add_model(session_factory, content=b"gone")
    (get_settings().originals_dir / _original(b"gone").removeprefix("originals/")).unlink()

    with get_engine().connect() as connection, connection.begin():
        with pytest.raises(backup_copy.CannotBackUpError) as refusal:
            backup_copy.read_facts(connection)

        assert refusal.value.problem is BackupProblem.FILE_MISSING


@pytest.mark.postgres
def test_a_backup_that_cannot_be_made_names_itself_before_it_says_why(
    session_factory: Factory, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    add_model(session_factory, content=b"gone")
    (get_settings().originals_dir / _original(b"gone").removeprefix("originals/")).unlink()

    with session_factory() as session, session.begin():
        session.add(DataMark(id=SINGLE_ROW, mark=UUID(OWN_MARK)))

    assert backup_copy.main() == 1

    lines = [line.split(" ", 1) for line in capsys.readouterr().out.splitlines()]
    assert [key for key, _ in lines] == ["name", "mark", "at", "failed"]
    assert (lines[1][1], lines[3][1]) == (OWN_MARK, "file_missing")

    def refuse(*_: object, **__: object) -> None:
        raise PermissionError

    monkeypatch.setattr(backup_copy, "_hold_pictures", refuse)
    assert backup_copy.main() == 1
    assert capsys.readouterr().out.endswith("failed file_copy\n")


@pytest.mark.postgres
def test_a_picture_that_was_just_replaced_asks_for_a_new_snapshot(
    session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(borrowed, "last_pictures_of_prints", lambda _: {"prints/one/replaced"})

    with get_engine().connect() as connection, connection.begin():
        assert backup_copy.read_facts(connection) is None
        settled = backup_copy.read_facts(connection, may_miss_pictures=True)

    assert settled is not None
    assert settled.files == ()


@pytest.mark.postgres
def test_how_a_backup_ended_is_written_down_once(session_factory: Factory) -> None:
    for _ in range(2):
        server_steps.main(["backup-finished", NAME, str(514 * MB)])
        server_steps.main(["backup-failed", "2026-01-16-0300", "no_room"])

    [finished] = sentences_of(session_factory, "backup.finished")
    [failed] = sentences_of(session_factory, "backup.failed")
    assert "514 MB" in finished
    assert "full" in failed


# --- Putting the files back -----------------------------------------------------------------------


def test_missing_and_damaged_files_come_back_and_others_stay() -> None:
    originals = get_settings().originals_dir
    whole = _write(originals, _original(b"whole").removeprefix("originals/"), b"whole")
    damaged = _write(originals, _original(b"damaged").removeprefix("originals/"), b"dam")
    own = _write(originals, _original(b"added later").removeprefix("originals/"), b"added later")
    os.utime(whole, (5, 5))
    archive = archive_of(
        {
            f"files/{_original(b'whole')}": b"whole",
            f"files/{_original(b'damaged')}": b"damaged",
            f"files/{_original(b'missing')}": b"missing",
            "files/pictures/prints/one/picture": b"picture",
            "files/pictures/alerts/one/two": b"of an alert",
            "files/pictures/saved/one/two.jpg": b"saved",
            "files/pictures/trials/one/two.jpg": b"in a trial",
        }
    )

    assert server_steps.put_back_files(archive) == 6

    assert damaged.read_bytes() == b"damaged"
    assert own.read_bytes() == b"added later"
    assert whole.stat().st_mtime == 5
    assert len(contents_of(originals)) == 4
    picture = get_settings().pictures_dir / "prints/one/picture"
    assert (picture.read_bytes(), picture.stat().st_mtime) == (b"picture", 1_000_000)


@pytest.mark.parametrize(
    "path",
    [
        "files/originals/../../outside",
        "files/originals/ab/" + "c" * 64,
        "files/pictures/prints/../../outside",
        "files/pictures/prints/.hidden",
        "files/derived/x",
        "/etc/outside",
    ],
)
def test_a_file_never_leaves_its_folder(path: str, tmp_path: Path) -> None:
    with pytest.raises(server_steps.StepRefused):
        server_steps.put_back_files(archive_of({path: b"x"}))

    assert contents_of(tmp_path) == {}


def test_a_file_that_differs_from_its_checksum_replaces_nothing() -> None:
    path = _original(b"right")
    present = _write(get_settings().originals_dir, path.removeprefix("originals/"), b"broken")
    archive = archive_of({f"files/{path}": b"wrong"}, claimed={f"files/{path}": b"right"})

    with pytest.raises(server_steps.StepRefused):
        server_steps.put_back_files(archive)

    assert present.read_bytes() == b"broken"
    assert len(contents_of(get_settings().originals_dir)) == 1


def test_an_original_only_comes_back_with_the_content_of_its_name() -> None:
    path = _original(b"healthy")
    present = _write(get_settings().originals_dir, path.removeprefix("originals/"), b"healthy")

    with pytest.raises(server_steps.StepRefused):
        server_steps.put_back_files(archive_of({f"files/{path}": b"altered"}))

    assert present.read_bytes() == b"healthy"


def test_a_picture_that_is_there_stays_and_an_empty_one_comes_back() -> None:
    present = _write(get_settings().pictures_dir, "ai/evidence/present.jpg", b"present")
    empty = _write(get_settings().pictures_dir, "ai/evidence/empty.jpg", b"")
    archive = archive_of(
        {
            "files/pictures/ai/evidence/present.jpg": b"another",
            "files/pictures/ai/evidence/empty.jpg": b"whole",
        }
    )

    assert server_steps.put_back_files(archive) == 1
    assert (present.read_bytes(), empty.read_bytes()) == (b"present", b"whole")


def test_only_files_that_are_missing_need_room(set_free: SetFree) -> None:
    present = _original(b"present")
    _write(get_settings().originals_dir, present.removeprefix("originals/"), b"present")
    set_free(300 * MB)
    lines = f"{500 * MB} {present}\n"

    assert server_steps.has_room(io.StringIO(lines), 50 * MB)
    assert not server_steps.has_room(io.StringIO(lines), 150 * MB)
    assert not server_steps.has_room(
        io.StringIO(f"{lines}{90 * MB} {_original(b'other')}\n"), 50 * MB
    )


# --- The database ---------------------------------------------------------------------------------


@pytest.fixture
def copied_database(migrated_database_url: str) -> Iterator[str]:
    """The database that ``pg_restore`` filled, of an earlier version, beside the present one."""
    server = create_engine(migrated_database_url, isolation_level="AUTOCOMMIT")
    name = f"{make_url(migrated_database_url).database}_restoring"

    with server.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))

    yield name

    with server.connect() as connection:
        connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))

    server.dispose()


@pytest.mark.postgres
def test_the_copy_is_complete_before_it_is_taken_into_use(
    session_factory: Factory,
    copied_database: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("FILAMENTRY_DATABASE_URL", "ALEMBIC_DATABASE_URL"):
        monkeypatch.setenv(name, os.environ["FILAMENTRY_DATABASE_URL"])

    monkeypatch.chdir(API_ROOT)
    assert server_steps.main(["is-in-use", NAME]) == server_steps.SAYS_NO

    steps = ["prepare-database", copied_database, NAME, AT.isoformat()]
    assert server_steps.main(steps) == 0

    # This process works in the copy from then on, as it will after the switch.
    assert server_steps.main(["is-in-use", NAME]) == 0
    assert server_steps.main(["is-in-use", "2026-01-14-0300"]) == server_steps.SAYS_NO

    with get_engine().connect() as copy:
        assert copy.scalar(text("SELECT current_database()")) == copied_database
        assert copy.scalar(select(func.count()).select_from(SignInSession)) == 0

    with unit_of_work() as session:
        assert auth.restored_from(session) == AT

    # The present data knows nothing of it.
    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Restore)) == 0


@pytest.mark.postgres
def test_a_newer_backup_is_not_understood(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(API_ROOT)

    assert server_steps.main(["knows-revision", "0011_storage"]) == 0
    assert server_steps.main(["knows-revision", "9999_later"]) == server_steps.SAYS_NO


@pytest.mark.postgres
def test_a_stopped_restore_is_told_with_its_reason(session_factory: Factory) -> None:
    assert server_steps.main(["restore-stopped", NAME, AT.isoformat(), "newer_version"]) == 0
    # A backup that is too damaged to tell its time.
    assert server_steps.main(["restore-stopped", NAME, "", "file_damaged"]) == 0

    entries = sentences_of(session_factory, "restore.stopped")

    assert "newer version" in entries[0]
    assert NAME in entries[1]
