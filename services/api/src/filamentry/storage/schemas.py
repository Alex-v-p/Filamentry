"""Answers of the storage routes. Codes, sizes and times; never a folder or a path of the server."""

from pydantic import BaseModel, ConfigDict

from filamentry.core.quantities import UtcInstant
from filamentry.storage.contracts import (
    BackupProblem,
    BackupState,
    RestoreOutcome,
    RestoreProblem,
    StoredKind,
    WaitingWork,
    Whose,
)
from filamentry.storage.health import LinkState, WorkerState


class _FromFacts(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- What is where --------------------------------------------------------------------------------


class UsageRow(BaseModel):
    kind: StoredKind
    # None: not added up yet ("Adding up the space used."), or a part of it can't be read.
    size_bytes: int | None
    # Whether something came since the last good backup. None: unknown, not in a backup, or none is.
    has_newer_changes: bool | None


class BackupOut(_FromFacts):
    name: str
    state: BackupState
    at: UtcInstant | None
    size_bytes: int | None
    problem: BackupProblem | None


class BackupChoiceOut(BaseModel):
    """One of "Go back to". ``name`` goes in the command of the guide."""

    name: str
    at: UtcInstant
    size_bytes: int | None
    whose: Whose
    # Only for one that is yours.
    changes_since: int | None
    made_before_restore_at: UtcInstant | None
    is_suggested: bool


class RestoreOut(_FromFacts):
    backup_name: str
    backup_at: UtcInstant | None
    ended_at: UtcInstant
    outcome: RestoreOutcome
    problem: RestoreProblem | None


class BackupsOut(BaseModel):
    good_count: int
    # None: at least one of them doesn't tell its size.
    good_size_bytes: int | None
    # How many of the good ones hold other data. The last try and the last good one never do.
    other_data_count: int
    is_running: bool
    # False: the folder is closed to the app, so nothing is known about the backups in it.
    can_read_folder: bool
    # A restore broke off. No backup can be made until it is finished or undone.
    is_restore_halfway: bool
    last_try: BackupOut | None
    last_good: BackupOut | None
    # The time of a restore: there are good ones of this data, but none since then.
    none_since_restore_at: UtcInstant | None
    # Those of this data first, then those of other data, each newest first.
    choices: list[BackupChoiceOut]
    # Since the last good backup, or at all without one.
    own_models_since: int
    last_restore: RestoreOut | None
    shows_stopped_restore: bool


class DiskStateOut(_FromFacts):
    free_bytes: int | None
    is_low: bool
    has_room_for_previews: bool
    has_room_for_files: bool
    can_save: bool
    can_reach_files: bool
    files_lost_at: UtcInstant | None


class StorageOut(BaseModel):
    rows: list[UsageRow]
    # The oldest count of the rows. None: not every row has a size.
    counted_at: UtcInstant | None
    disk: DiskStateOut
    backups: BackupsOut


class ClearedOut(BaseModel):
    freed_bytes: int
    # False: too little room, so previews come back once there is 1 GB free.
    has_room_for_previews: bool


# --- Health ---------------------------------------------------------------------------------------


class WorkerHealthOut(_FromFacts):
    state: WorkerState
    stopped_at: UtcInstant | None
    not_done: list[WaitingWork]
    waiting_jobs: int


class OfflineFolderOut(_FromFacts):
    name: str
    since: UtcInstant | None


class LinkHealthOut(_FromFacts):
    state: LinkState
    since: UtcInstant | None
    paused_until: UtcInstant | None


class HealthOut(_FromFacts):
    """Without a row for the database: when it is away, this answer is a refusal (503)."""

    checked_at: UtcInstant
    version: str
    worker: WorkerHealthOut
    offline_folders: list[OfflineFolderOut]
    printer: LinkHealthOut
    ai: LinkHealthOut
    is_all_well: bool
