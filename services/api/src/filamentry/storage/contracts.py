"""What the storage module knows, without SQLAlchemy or HTTP. No other module calls it."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class StoredKind(StrEnum):
    """The rows of "What is where" (docs/design/D9.md)."""

    ORIGINALS = "originals"
    DATABASE = "database"
    PREVIEWS = "previews"
    PICTURES = "pictures"
    CACHE = "cache"


class BackupState(StrEnum):
    # Only while the script really runs; one that was cut off reads as failed.
    RUNNING = "running"
    GOOD = "good"
    FAILED = "failed"


class Whose(StrEnum):
    """Which data a backup holds, compared with the data in use."""

    YOURS = "yours"
    # Of this data, from before a restore of an older backup: it holds what that restore left out.
    BEFORE_RESTORE = "before_restore"
    OTHER_DATA = "other_data"


class BackupProblem(StrEnum):
    """Why a backup failed. ``scripts/backup`` writes these words."""

    NO_ROOM = "no_room"
    FILE_MISSING = "file_missing"
    FILE_DAMAGED = "file_damaged"
    DATABASE_COPY = "database_copy"
    FILE_COPY = "file_copy"
    STOPPED = "stopped"
    NO_FOLDER = "no_folder"
    # No backup is made until that restore is finished or undone.
    RESTORE_HALFWAY = "restore_halfway"
    # It has no end at all: the power went out, or the script was killed.
    CUT_OFF = "cut_off"


class RestoreOutcome(StrEnum):
    RESTORED = "restored"
    STOPPED = "stopped"


class RestoreProblem(StrEnum):
    """Why a restore stopped. ``scripts/restore`` hands these words over."""

    NOT_FINISHED_BACKUP = "not_finished_backup"
    FILE_DAMAGED = "file_damaged"
    NEWER_VERSION = "newer_version"
    NO_ROOM = "no_room"
    DATABASE = "database"
    FILE_COPY = "file_copy"
    DID_NOT_START = "did_not_start"
    STOPPED = "stopped"


@dataclass(frozen=True)
class Backup:
    """One folder in ``backups``, as its ``result.json`` tells. ``None`` is unknown."""

    name: str
    state: BackupState
    # The moment its copy of the database was started: what came later isn't in it.
    at: datetime | None
    finished_at: datetime | None = None
    size_bytes: int | None = None
    # How many entries of the history and original files its copy holds.
    entries: int | None = None
    originals: int | None = None
    problem: BackupProblem | None = None
    # Which set of data it is of. For comparing only, so it stays out of every message.
    mark: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class SignOfLife:
    """One part of the worker, and how long it may stay silent."""

    name: str
    last_sign_at: datetime
    max_silence_s: float


class WaitingWork(StrEnum):
    """What doesn't happen while a part of the background work stands still."""

    PRINTER = "printer"
    FILES = "files"
    AI = "ai"
