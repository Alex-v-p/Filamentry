"""The backups in the ``backups`` folder, which this only reads. ``scripts/backup`` makes them.

Each has a ``result.json`` that says how it went. Everything else in the folder of a backup is
closed to the app, and nothing here ever gives a path.
"""

import logging
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, ValidationError

from filamentry.core.settings import get_settings
from filamentry.storage.contracts import Backup, BackupProblem, BackupState

logger = logging.getLogger(__name__)

# Local date and time, as in 2026-01-15-0300. A second one in the same minute gets "-2".
NAME = re.compile(r"\d{4}-\d{2}-\d{2}-\d{4}(-\d{1,3})?")
NAME_LENGTH = len("2026-01-15-0300")
RESULT_FILE = "result.json"
# ``scripts/backup`` and ``scripts/restore`` touch it every 20 s as long as they run. The lock on it
# is theirs alone: with Docker Desktop a lock on the host can't be seen in a container.
LOCK_FILE = ".lock"
RUNS_WITHIN_S = 60
MAX_RESULT_BYTES = 64 * 1024


class _Result(BaseModel):
    """``result.json``. Both scripts and this class know its keys."""

    format: Literal[1]
    state: BackupState
    at: AwareDatetime | None = None
    finished_at: AwareDatetime | None = None
    size_bytes: int | None = Field(default=None, ge=0)
    entries: int | None = Field(default=None, ge=0)
    originals: int | None = Field(default=None, ge=0)
    problem: BackupProblem | None = None
    mark: str | None = None


def is_script_running() -> bool:
    """Whether a backup or a restore runs. One that was killed still counts for a minute."""
    try:
        touched_at = (get_settings().backups_dir / LOCK_FILE).stat().st_mtime
    except OSError:
        return False

    return time.time() - touched_at < RUNS_WITHIN_S


def can_read_folder() -> bool:
    """False when the folder is there and closed to the app. Without a folder there is no backup."""
    try:
        next(get_settings().backups_dir.iterdir(), None)
    except FileNotFoundError:
        return True
    except OSError:
        return False

    return True


def list_backups() -> list[Backup]:
    """Every backup, newest first by its name, which is its time.

    One without an end counts as failed, unless it is the newest and a script still runs.
    """
    try:
        names = sorted(
            (
                path.name
                for path in get_settings().backups_dir.iterdir()
                if NAME.fullmatch(path.name) and path.is_dir() and not path.is_symlink()
            ),
            reverse=True,
        )
    except OSError:
        return []

    is_running = is_script_running()

    return [
        _read(get_settings().backups_dir / name, may_be_running=is_running and position == 0)
        for position, name in enumerate(names)
    ]


def _read(folder: Path, *, may_be_running: bool) -> Backup:
    result = _result_of(folder)

    if result is None or result.state is BackupState.RUNNING:
        if may_be_running:
            return Backup(
                folder.name,
                BackupState.RUNNING,
                result.at if result else None,
                mark=result.mark if result else None,
            )

        return _cut_off(folder, result)

    if result.state is BackupState.GOOD and not _is_complete(result):
        return _cut_off(folder, result)

    return Backup(
        name=folder.name,
        state=result.state,
        at=result.at,
        finished_at=result.finished_at,
        size_bytes=result.size_bytes,
        entries=result.entries,
        originals=result.originals,
        problem=result.problem,
        mark=result.mark,
    )


def _cut_off(folder: Path, result: _Result | None) -> Backup:
    return Backup(
        folder.name,
        BackupState.FAILED,
        result.at if result else None,
        problem=BackupProblem.CUT_OFF,
        mark=result.mark if result else None,
    )


def _is_complete(result: _Result) -> bool:
    """A good backup knows all of this; without it nothing true can be said about it.

    Not its size: a backup without that is as good, and ``scripts/restore`` puts it back too.
    """
    return None not in (result.at, result.entries, result.originals)


def _result_of(folder: Path) -> _Result | None:
    try:
        with (folder / RESULT_FILE).open("rb") as file:
            return _Result.model_validate_json(file.read(MAX_RESULT_BYTES))
    except (OSError, ValidationError) as error:
        logger.info("A backup has no readable result (%s)", type(error).__name__)

        return None


def time_of(backup: Backup) -> datetime:
    """For a good backup, which always has one."""
    if backup.at is None:
        raise ValueError("This backup has no time.")

    return backup.at
