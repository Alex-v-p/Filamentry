"""What belongs in a backup: ``python -m filamentry.storage.backup_copy``, for ``scripts/backup``.

It holds one snapshot of the database open and says what that names, so that the script copies the
database and the files of the very same moment. It ends when the script closes its input.

The answer is one fact per line, then one line per file, then ``ready``:

    name 2026-01-15-0300
    file <sha-256> <bytes> <path below /data>

Or, when it can't be made, the name, mark and time of the attempt, and then ``failed <problem>``.
"""

import hashlib
import os
import shutil
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from importlib.metadata import version
from pathlib import Path

from sqlalchemy import Connection, func, select, text
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.core.clock import local_timezone
from filamentry.core.database import get_engine
from filamentry.core.settings import get_settings
from filamentry.library import storage as library_files
from filamentry.storage import borrowed, history
from filamentry.storage.contracts import BackupProblem
from filamentry.storage.whose import read_mark

# The pictures of a running print are replaced all the time, so the backup holds its own links to
# them. ``scripts/backup`` takes this folder out of the paths again.
HELD_FOLDER = ".backup"
# A picture can be replaced between the snapshot and the link. Then a new snapshot is taken.
MOST_SNAPSHOTS = 4


@dataclass(frozen=True)
class FileInBackup:
    sha256: str
    size_bytes: int
    path: str


@dataclass(frozen=True)
class CopyFacts:
    snapshot: str
    at: datetime
    entries: int
    originals: int
    revision: str
    database_bytes: int
    files: tuple[FileInBackup, ...]
    # Of the set of data, from the same snapshot as everything else.
    mark: str | None = field(repr=False)


class CannotBackUpError(Exception):
    """``at`` and ``mark`` are of the snapshot that it failed with."""

    def __init__(self, problem: BackupProblem, at: datetime, mark: str | None) -> None:
        super().__init__(problem)
        self.problem = problem
        self.at = at
        self.mark = mark


class _FileMissingError(Exception):
    """An original file isn't on the disk."""


def read_facts(connection: Connection, *, may_miss_pictures: bool = False) -> CopyFacts | None:
    """The facts of one snapshot, which lasts as long as the transaction of ``connection``.

    None when a picture disappeared meanwhile, unless it may be missing.
    """
    session = Session(bind=connection)
    # The first statement: it decides which moment the snapshot is of.
    snapshot, at = session.execute(select(func.pg_export_snapshot(), func.now())).one()
    mark = read_mark(session)

    try:
        pictures = _hold_pictures(session, may_miss=may_miss_pictures)

        if pictures is None:
            return None

        originals = _originals(session)
    except _FileMissingError as error:
        raise CannotBackUpError(BackupProblem.FILE_MISSING, at, mark) from error
    except OSError as error:
        raise CannotBackUpError(BackupProblem.FILE_COPY, at, mark) from error

    return CopyFacts(
        snapshot=snapshot,
        at=at,
        entries=activity.count_entries(session, without_actions=history.NOT_A_CHANGE),
        originals=len(originals),
        revision=session.execute(text("SELECT version_num FROM alembic_version")).scalar_one(),
        database_bytes=session.execute(
            select(func.pg_database_size(func.current_database()))
        ).scalar_one(),
        files=(*originals, *pictures),
        mark=mark,
    )


def _originals(session: Session) -> list[FileInBackup]:
    files = []

    for sha256, size_bytes in borrowed.original_files(session):
        # A backup without it would claim more than it holds.
        if not library_files.original_path(sha256).is_file():
            raise _FileMissingError

        files.append(FileInBackup(sha256, size_bytes, f"originals/{sha256[:2]}/{sha256}"))

    return files


def _hold_pictures(session: Session, *, may_miss: bool) -> list[FileInBackup] | None:
    root = get_settings().pictures_dir
    in_use = borrowed.alert_and_trial_pictures(session) | borrowed.last_pictures_of_prints(session)
    held = []

    for relative in sorted(in_use):
        link = root / HELD_FOLDER / relative

        try:
            _hold(root / relative, link)
        except FileNotFoundError:
            if may_miss:
                continue

            return None

        with link.open("rb") as file:
            sha256 = hashlib.file_digest(file, "sha256").hexdigest()

        held.append(FileInBackup(sha256, link.stat().st_size, f"pictures/{HELD_FOLDER}/{relative}"))

    return held


def _hold(picture: Path, link: Path) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)

    try:
        os.link(picture, link)
    except FileExistsError:
        # From the snapshot before. A picture never changes under its name.
        return
    except FileNotFoundError:
        raise
    except OSError:
        # Some network shares know no links.
        shutil.copy2(picture, link)


def let_go_of_pictures() -> None:
    shutil.rmtree(get_settings().pictures_dir / HELD_FOLDER, ignore_errors=True)


def _lines_of_attempt(at: datetime, mark: str | None) -> Iterator[str]:
    """What the script needs for a folder with a result, also when nothing comes after it."""
    yield f"name {at.astimezone(local_timezone()):%Y-%m-%d-%H%M}"

    # Before the time: at that line the script writes its first result, which stays when it is cut
    # off.
    if mark:
        yield f"mark {mark}"

    yield f"at {at.isoformat()}"


def lines_of(facts: CopyFacts) -> Iterator[str]:
    yield f"snapshot {facts.snapshot}"
    yield from _lines_of_attempt(facts.at, facts.mark)
    yield f"entries {facts.entries}"
    yield f"originals {facts.originals}"
    yield f"revision {facts.revision}"
    yield f"version {version('filamentry')}"
    yield f"database_bytes {facts.database_bytes}"
    yield f"file_bytes {sum(file.size_bytes for file in facts.files)}"

    for file in facts.files:
        yield f"file {file.sha256} {file.size_bytes} {file.path}"

    yield "ready"


def lines_of_failure(refusal: CannotBackUpError) -> Iterator[str]:
    yield from _lines_of_attempt(refusal.at, refusal.mark)
    yield f"failed {refusal.problem}"


def main() -> int:
    # Left behind by a backup that was killed; ``scripts/backup`` lets only one run.
    let_go_of_pictures()

    try:
        for attempt in range(1, MOST_SNAPSHOTS + 1):
            with (
                get_engine()
                .connect()
                .execution_options(isolation_level="REPEATABLE READ") as connection,
                connection.begin(),
            ):
                facts = read_facts(connection, may_miss_pictures=attempt == MOST_SNAPSHOTS)

                if facts is None:
                    continue

                sys.stdout.write("\n".join(lines_of(facts)) + "\n")
                sys.stdout.flush()
                # The snapshot must last until the script has its copies.
                sys.stdin.read()

                return 0
    except CannotBackUpError as refusal:
        sys.stdout.write("\n".join(lines_of_failure(refusal)) + "\n")
    finally:
        let_go_of_pictures()

    return 1


if __name__ == "__main__":
    sys.exit(main())
