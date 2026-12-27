"""The steps of ``scripts/backup`` and ``scripts/restore`` that need the app itself.

``python -m filamentry.storage.server_steps <step> …``, inside the API container. The scripts do
the rest: they copy, ask the owner and put the databases in each other's place.
"""

import argparse
import hashlib
import os
import re
import sys
import tarfile
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import IO

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import make_url, select, text
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityFilter, ActorType
from filamentry.activity.sentences import moment
from filamentry.ai import frames
from filamentry.auth import service as auth
from filamentry.auth.contracts import SetupReason
from filamentry.core import database, disk
from filamentry.core.database import unit_of_work
from filamentry.core.ids import new_id
from filamentry.core.settings import get_settings
from filamentry.storage import history, restores
from filamentry.storage.backups import time_of
from filamentry.storage.contracts import (
    Backup,
    BackupProblem,
    BackupState,
    RestoreOutcome,
    RestoreProblem,
)
from filamentry.storage.models import Restore
from filamentry.storage.whose import changes_since, left_behind_at, present_data, whose

# The image holds the migrations beside the app, and Compose starts every process there.
ALEMBIC_FILE = Path("alembic.ini")
# Room that stays free beside what a restore needs.
SPARE_BYTES = 200_000_000
CHUNK_BYTES = 1024 * 1024

ORIGINAL = re.compile(r"originals/(?P<start>[0-9a-f]{2})/(?P<sha256>(?P=start)[0-9a-f]{62})")
# Every folder that ``borrowed`` names pictures of.
PICTURE = re.compile(
    r"pictures/(?:ai|alerts|prints|saved|trials)(?:/[A-Za-z0-9_-][A-Za-z0-9._-]*)+"
)


class StepRefused(Exception):
    """Something in the backup isn't what it should be."""


# --- Before a restore -----------------------------------------------------------------------------


def knows_revision(revision: str) -> bool:
    """Whether this version can read a database of that revision, and bring it up to date."""
    known = ScriptDirectory.from_config(Config(str(ALEMBIC_FILE))).walk_revisions()

    return revision in {script.revision for script in known}


def describe(session: Session, backup: Backup) -> str:
    """What the question in the terminal goes by: when it was, whose it is, and what is lost."""
    present = present_data(session)
    changes = changes_since(backup, present)
    restored_at = left_behind_at(backup, present)
    facts = {
        "when": moment(time_of(backup)),
        "whose": whose(backup, present),
        "changes": "unknown" if changes is None else changes,
        "restored_at": moment(restored_at) if restored_at else "",
        "is_set_up": "yes" if _is_set_up(session) else "no",
    }

    return "".join(f"{key} {value}\n" for key, value in facts.items())


def _is_set_up(session: Session) -> bool:
    """False only when there is nothing to lose: no password was ever chosen and nothing done.

    There can be data without a password: with sign-in turned off, now or before, or after a reset.
    """
    if not get_settings().auth_enabled:
        return True

    needed = auth.setup_needed(session)

    if needed is None or needed.reason is SetupReason.RESET:
        return True

    by_owner = ActivityFilter(actor_types=(ActorType.OWNER,))

    return activity.list_events(session, by_owner, limit=1)[1] > 0


def has_room(lines: IO[str], database_bytes: int) -> bool:
    """``lines`` has the size and path of every file in the backup. Files that are there already
    need no room."""
    needed = database_bytes + SPARE_BYTES

    for line in lines:
        size, _, path = line.strip().partition(" ")

        if not _target_of(path).exists():
            needed += int(size)

    return disk.free_in(get_settings().originals_dir) >= needed


# --- The files ------------------------------------------------------------------------------------


def _target_of(path: str) -> Path:
    """Where a file of a backup goes. The path comes from outside, so only known forms count."""
    settings = get_settings()

    if ORIGINAL.fullmatch(path):
        return settings.originals_dir / path.removeprefix("originals/")

    if PICTURE.fullmatch(path):
        return settings.pictures_dir / path.removeprefix("pictures/")

    raise StepRefused("The backup holds a file with an unknown name.")


def put_back_files(archive: IO[bytes]) -> int:
    """Adds the files that are missing, from a tar that starts with the list of checksums.

    A file that is there is only replaced when it is damaged. Nothing is ever deleted. Returns how
    many were written.
    """
    written = 0

    with tarfile.open(fileobj=archive, mode="r|") as tar:
        members = iter(tar)
        checksums = _read_checksums(tar, next(members, None))

        for member in members:
            if member.isdir():
                continue

            path = member.name.removeprefix("files/")
            data = tar.extractfile(member) if member.isreg() else None

            if data is None or path not in checksums:
                raise StepRefused("The backup holds a file that isn't in its list.")

            target = _target_of(path)
            sha256 = checksums[path]
            original = ORIGINAL.fullmatch(path)

            if original and original["sha256"] != sha256:
                raise StepRefused(
                    "The backup holds an original with another content than its name."
                )

            if _is_whole(target, sha256 if original else None):
                continue

            _put_back(data, target, sha256, member.mtime)
            written += 1

    return written


def _read_checksums(tar: tarfile.TarFile, first: tarfile.TarInfo | None) -> dict[str, str]:
    data = tar.extractfile(first) if first and first.name == "checksums" else None

    if data is None:
        raise StepRefused("The backup has no list of its files.")

    pairs = (line.split("  ", 1) for line in data.read().decode().splitlines())

    return {path.removeprefix("files/"): sha256 for sha256, path in pairs}


def _is_whole(target: Path, sha256: str | None) -> bool:
    """Whether the present file can stay. The name of a picture doesn't tell what it holds, so with
    ``sha256`` None any picture that can be read stays."""
    try:
        present = _hash_of(target)

        return present == sha256 if sha256 else target.stat().st_size > 0
    except OSError:
        return False


def _put_back(data: IO[bytes], target: Path, sha256: str, written_at: float) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    unfinished = target.with_name(f".incoming-{new_id()}")
    digest = hashlib.sha256()

    try:
        with unfinished.open("wb") as file:
            while chunk := data.read(CHUNK_BYTES):
                digest.update(chunk)
                file.write(chunk)

            file.flush()
            os.fsync(file.fileno())

        if digest.hexdigest() != sha256:
            raise StepRefused("A file changed on its way back.")

        # Its age decides how long a picture is kept, and whether a backup has it.
        os.utime(unfinished, (written_at, written_at))
        unfinished.chmod(0o440)
        unfinished.replace(target)
    finally:
        unfinished.unlink(missing_ok=True)


def _hash_of(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


# --- The database ---------------------------------------------------------------------------------


def use_database(name: str) -> None:
    """From here on this process works in another database of the same server."""
    url = make_url(get_settings().database_url.get_secret_value()).set(database=name)
    address = url.render_as_string(hide_password=False)
    os.environ["FILAMENTRY_DATABASE_URL"] = address
    os.environ["ALEMBIC_DATABASE_URL"] = address

    get_settings.cache_clear()
    database.get_engine.cache_clear()
    database.get_session_factory.cache_clear()


def prepare_database(
    name: str, backup_name: str, at: datetime, *, replaces_other_data: bool
) -> None:
    """Brings the copy up to date and writes the restore down in it, before it is taken into use.

    So nothing is left to do after the switch that could be forgotten when the power goes out.
    """
    use_database(name)
    command.upgrade(Config(str(ALEMBIC_FILE)), "head")

    with unit_of_work() as session:
        restores.note_restored(session, backup_name, at, replaces_other_data=replaces_other_data)


def is_in_use(backup_name: str) -> bool:
    """Whether the database of the app is the one that this backup brought back, up to date."""
    with unit_of_work() as session:
        newest = session.scalars(
            select(Restore)
            .where(Restore.outcome == RestoreOutcome.RESTORED)
            .order_by(Restore.ended_at.desc())
            .limit(1)
        ).first()
        revision = session.execute(text("SELECT version_num FROM alembic_version")).scalar_one()

    head = ScriptDirectory.from_config(Config(str(ALEMBIC_FILE))).get_current_head()

    return newest is not None and newest.backup_name == backup_name and revision == head


# --- The command ----------------------------------------------------------------------------------


def _optional_instant(value: str) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="filamentry.storage.server_steps")
    steps = parser.add_subparsers(dest="step", required=True)

    step = steps.add_parser("backup-finished")
    step.add_argument("name")
    step.add_argument("size_bytes", type=int)

    step = steps.add_parser("backup-failed")
    step.add_argument("name")
    step.add_argument("problem", type=BackupProblem)
    # For one without a folder, or without a result in it. Its name is then only a moment.
    step.add_argument("--no-result", action="store_true")

    step = steps.add_parser("knows-revision")
    step.add_argument("revision")

    step = steps.add_parser("describe")
    step.add_argument("name")
    step.add_argument("at", type=datetime.fromisoformat)
    step.add_argument("entries", type=int)
    # Left out for a backup without one.
    step.add_argument("--mark")

    step = steps.add_parser("has-room")
    step.add_argument("database_bytes", type=int)

    steps.add_parser("put-back-files")
    steps.add_parser("keep-pictures")

    step = steps.add_parser("prepare-database")
    step.add_argument("database")
    step.add_argument("name")
    step.add_argument("at", type=datetime.fromisoformat)
    step.add_argument("--replaces-other-data", action="store_true")

    step = steps.add_parser("is-in-use")
    step.add_argument("name")

    step = steps.add_parser("restore-stopped")
    step.add_argument("name")
    step.add_argument("at", type=_optional_instant)
    step.add_argument("problem", type=RestoreProblem)

    return parser.parse_args(argv)


def run(arguments: argparse.Namespace) -> bool:
    """Whether the answer is yes, or the step was done."""
    match arguments.step:
        case "backup-finished":
            with unit_of_work() as session:
                history.backup_finished(session, arguments.name, arguments.size_bytes)

            # The script now removes the data that a restore replaced.
            frames.let_go_of_older_pictures()
        case "backup-failed":
            with unit_of_work() as session:
                history.backup_failed(
                    session,
                    arguments.name,
                    arguments.problem,
                    has_result=not arguments.no_result,
                )
        case "knows-revision":
            return knows_revision(arguments.revision)
        case "describe":
            backup = Backup(
                arguments.name,
                BackupState.GOOD,
                arguments.at,
                entries=arguments.entries,
                mark=arguments.mark,
            )

            with unit_of_work() as session:
                sys.stdout.write(describe(session, backup))
        case "has-room":
            return has_room(sys.stdin, arguments.database_bytes)
        case "put-back-files":
            # Before they are there: the next clean-up may not know them.
            frames.keep_older_pictures()
            put_back_files(sys.stdin.buffer)
        case "keep-pictures":
            frames.keep_older_pictures()
        case "prepare-database":
            prepare_database(
                arguments.database,
                arguments.name,
                arguments.at,
                replaces_other_data=arguments.replaces_other_data,
            )
        case "is-in-use":
            return is_in_use(arguments.name)
        case "restore-stopped":
            with unit_of_work() as session:
                restores.note_stopped(session, arguments.name, arguments.at, arguments.problem)

    return True


# The answer "no", apart from a step that broke off (1) and wrong arguments (2).
SAYS_NO = 3


def main(argv: Sequence[str] | None = None) -> int:
    try:
        return 0 if run(_arguments(argv)) else SAYS_NO
    except StepRefused as refusal:
        sys.stderr.write(f"{refusal}\n")

        return SAYS_NO


if __name__ == "__main__":
    sys.exit(main())
