"""Routes of the storage module.

None of them makes, restores or deletes a backup, or tells which command does: that happens on the
server only.
"""

from collections.abc import Callable

from fastapi import APIRouter
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep
from filamentry.core.disk import SpaceFor, has_space
from filamentry.core.errors import database_disk_is_full, is_database_disk_full
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.imports import service as imports
from filamentry.storage import backup_facts, clearing, health, state, usage
from filamentry.storage.backups import time_of
from filamentry.storage.contracts import StoredKind
from filamentry.storage.schemas import (
    BackupChoiceOut,
    BackupOut,
    BackupsOut,
    ClearedOut,
    DiskStateOut,
    HealthOut,
    RestoreOut,
    StorageOut,
    UsageRow,
)

router = APIRouter(prefix="/storage", tags=["storage"])


@router.get("")
def get_storage(session: SessionDep) -> StorageOut:
    facts = backup_facts.facts(session)
    counted = usage.counted(session)
    is_complete = len(counted) == len(StoredKind)

    return StorageOut(
        rows=[
            UsageRow(
                kind=kind,
                size_bytes=counted[kind].size_bytes if kind in counted else None,
                has_newer_changes=facts.newer_changes.get(kind),
            )
            for kind in StoredKind
        ],
        counted_at=min(row.measured_at for row in counted.values()) if is_complete else None,
        disk=DiskStateOut.model_validate(state.disk_state(session)),
        backups=_backups_out(facts),
    )


def _backups_out(facts: backup_facts.BackupFacts) -> BackupsOut:
    return BackupsOut(
        good_count=facts.good_count,
        good_size_bytes=facts.good_size_bytes,
        other_data_count=facts.other_data_count,
        is_running=facts.is_running,
        can_read_folder=facts.can_read_folder,
        is_restore_halfway=facts.is_restore_halfway,
        last_try=BackupOut.model_validate(facts.last_try) if facts.last_try else None,
        last_good=BackupOut.model_validate(facts.last_good) if facts.last_good else None,
        none_since_restore_at=facts.none_since_restore_at,
        choices=[
            BackupChoiceOut(
                name=choice.backup.name,
                at=time_of(choice.backup),
                size_bytes=choice.backup.size_bytes,
                whose=choice.whose,
                changes_since=choice.changes_since,
                made_before_restore_at=choice.made_before_restore_at,
                is_suggested=choice.is_suggested,
            )
            for choice in facts.choices
        ],
        own_models_since=facts.own_models_since,
        last_restore=RestoreOut.model_validate(facts.last_restore) if facts.last_restore else None,
        shows_stopped_restore=facts.shows_stopped_restore,
    )


@router.get("/state")
def get_disk_state(session: SessionDep) -> DiskStateOut:
    """For the bars on every page. Asked every 30 s, so it counts nothing."""
    return DiskStateOut.model_validate(state.disk_state(session))


@router.post("/previews/clear")
def clear_previews(session: SessionDep, actor: OwnerDep, key: IdempotencyKey) -> ClearedOut:
    kept = imports.folders_of_open_imports(session)

    return _clear(
        session,
        actor,
        key,
        scope="storage.clear_previews",
        delete_files=lambda: clearing.delete_preview_files(kept),
        note=clearing.note_cleared_previews,
    )


@router.post("/cache/clear")
def clear_cache(session: SessionDep, actor: OwnerDep, key: IdempotencyKey) -> ClearedOut:
    return _clear(
        session,
        actor,
        key,
        scope="storage.clear_cache",
        delete_files=clearing.delete_cache_files,
        note=clearing.note_cleared_cache,
    )


def _clear(
    session: Session,
    actor: Actor,
    key: str,
    *,
    scope: str,
    delete_files: Callable[[], int],
    note: Callable[[Session, Actor, int], None],
) -> ClearedOut:
    """Deletes the files, then writes it down.

    Clearing is the way out of a full disk, so it also works while the database can't write. The
    files are gone by then, which may have made the room, so that is tried once more. If it still
    can't, the answer is true but no entry says so; lost previews are found from the disk later.
    """
    freed: list[int] = []

    def clear() -> ClearedOut:
        if not freed:
            freed.append(delete_files())

        note(session, actor, freed[0])
        session.flush()

        return _cleared(freed[0])

    for _ in range(2):
        try:
            with session.begin_nested():
                return run_once(
                    session,
                    scope=scope,
                    key=key,
                    request={},
                    result_type=ClearedOut,
                    operation=clear,
                )
        except DBAPIError as error:
            if not is_database_disk_full(error):
                raise

            database_disk_is_full.set()

    return _cleared(freed[0])


def _cleared(freed_bytes: int) -> ClearedOut:
    return ClearedOut(freed_bytes=freed_bytes, has_room_for_previews=has_space(SpaceFor.PREVIEWS))


# --- Health ---------------------------------------------------------------------------------------


@router.get("/health")
def get_health(session: SessionDep) -> HealthOut:
    return HealthOut.model_validate(health.health(session))


@router.post("/health/check")
def check_health_now(session: SessionDep, key: IdempotencyKey) -> HealthOut:
    """ "Check now". Busy for 15 s at most; what gave no answer by then says so."""

    def check() -> HealthOut:
        did_answer = health.check_now()

        return HealthOut.model_validate(health.health(session, ai_gave_no_answer=not did_answer))

    return run_once(
        session,
        scope="storage.check_health",
        key=key,
        request={},
        result_type=HealthOut,
        operation=check,
    )
