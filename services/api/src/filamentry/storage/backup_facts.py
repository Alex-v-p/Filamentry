"""What the page says about backups: which are good, what changed since, and what a restore undid.

The rules are in docs/design/D9.md, "Backup". Facts only: the page makes the words.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.core.clock import utc_now
from filamentry.core.settings import get_settings
from filamentry.storage import borrowed, history
from filamentry.storage.backups import list_backups, time_of
from filamentry.storage.contracts import Backup, BackupState, RestoreOutcome, StoredKind
from filamentry.storage.models import Restore

MOST_CHOICES = 3
# One this new is the safety copy that the owner makes just before a restore.
SAFETY_COPY_AGE = timedelta(hours=1)


@dataclass(frozen=True)
class BackupChoice:
    """One of the backups under "Go back to"."""

    backup: Backup
    # None for one that holds another history than the present data, as after a restore or on a new
    # server.
    changes_since: int | None
    # The restore after which the present data went on without this backup.
    made_before_restore_at: datetime | None
    is_suggested: bool


@dataclass(frozen=True)
class BackupFacts:
    good_count: int
    # Of all good ones together. None: at least one doesn't tell its size.
    good_size_bytes: int | None
    is_running: bool
    # Also when it failed, or still runs.
    last_try: Backup | None
    # The good one that the table and the note go by.
    last_good: Backup | None
    # Per row that a backup holds: whether something came since. Empty without a good one.
    newer_changes: dict[StoredKind, bool]
    choices: tuple[BackupChoice, ...]
    # Models that the owner added since the last good backup, or at all without one.
    own_models_since: int
    last_restore: Restore | None
    # The last restore stopped, and no backup or restore came after it.
    shows_stopped_restore: bool


def facts(session: Session) -> BackupFacts:
    backups = list_backups()
    restores = _restores(session)
    done = [restore for restore in restores if restore.outcome == RestoreOutcome.RESTORED]

    good = [backup for backup in backups if backup.state is BackupState.GOOD]
    of_this_history = [
        backup
        for backup in good
        if _left_behind_at(backup, done) is None and changes_since(session, backup) is not None
    ]
    last_good = of_this_history[0] if of_this_history else None
    last_restore = restores[0] if restores else None

    return BackupFacts(
        good_count=len(good),
        good_size_bytes=_size_together(good),
        is_running=any(backup.state is BackupState.RUNNING for backup in backups),
        last_try=backups[0] if backups else None,
        last_good=last_good,
        newer_changes=_newer_changes(session, last_good),
        choices=_choices(session, good, done),
        own_models_since=borrowed.count_own_models(
            session, since=time_of(last_good) if last_good else None
        ),
        last_restore=last_restore,
        shows_stopped_restore=(
            last_restore is not None
            and last_restore.outcome == RestoreOutcome.STOPPED
            and not _was_tried_after(backups, last_restore.ended_at)
        ),
    )


def _size_together(backups: Sequence[Backup]) -> int | None:
    total = 0

    for backup in backups:
        if backup.size_bytes is None:
            return None

        total += backup.size_bytes

    return total


def _restores(session: Session) -> list[Restore]:
    return list(session.scalars(select(Restore).order_by(Restore.ended_at.desc(), Restore.id)))


def _left_behind_at(backup: Backup, done: Sequence[Restore]) -> datetime | None:
    """When a restore of an older backup made this one part of another history."""
    at = time_of(backup)

    for restore in done:
        if restore.backup_at is not None and restore.backup_at < at < restore.ended_at:
            return restore.ended_at

    return None


def _was_tried_after(backups: Sequence[Backup], moment: datetime) -> bool:
    return any(backup.at is not None and backup.at > moment for backup in backups)


def changes_since(session: Session, backup: Backup) -> int | None:
    """Entries are never deleted, so the difference is exact, whatever time they show.

    None when the backup has more of them: then it comes from another server.
    """
    return entries_since(session, backup.entries or 0)


def entries_since(session: Session, entries: int) -> int | None:
    now = activity.count_entries(session, without_actions=history.NOT_A_CHANGE)

    return now - entries if now >= entries else None


def _choices(
    session: Session, good: Sequence[Backup], done: Sequence[Restore]
) -> tuple[BackupChoice, ...]:
    shown = list(good[:MOST_CHOICES])
    restored_name = done[0].backup_name if done else None
    restored = next((backup for backup in good if backup.name == restored_name), None)

    # The backup that was put back is always there: it may be the only one of this history.
    if restored is not None and restored not in shown:
        shown[-1] = restored

    left_behind = {backup.name: _left_behind_at(backup, done) for backup in shown}
    suggested = _suggested(
        [backup for backup in shown if left_behind[backup.name] is None], restored
    )

    return tuple(
        BackupChoice(
            backup=backup,
            changes_since=(
                changes_since(session, backup) if left_behind[backup.name] is None else None
            ),
            made_before_restore_at=left_behind[backup.name],
            is_suggested=backup is suggested,
        )
        for backup in shown
    )


def _suggested(backups: Sequence[Backup], restored: Backup | None) -> Backup | None:
    if not backups:
        return None

    newest = backups[0]
    is_new = utc_now() - time_of(newest) < SAFETY_COPY_AGE

    # The one that was put back is what the owner chose, however new it is.
    if is_new and newest is not restored and len(backups) > 1:
        return backups[1]

    return newest


# --- "newer changes not yet" ----------------------------------------------------------------------


def _newer_changes(session: Session, last_good: Backup | None) -> dict[StoredKind, bool]:
    if last_good is None:
        return {}

    return {
        StoredKind.ORIGINALS: _has_newer_originals(session, last_good),
        StoredKind.DATABASE: bool(changes_since(session, last_good)),
        StoredKind.PICTURES: _has_newer_pictures(session, time_of(last_good)),
    }


def _has_newer_originals(session: Session, backup: Backup) -> bool:
    until = borrowed.count_originals(session, until=time_of(backup))

    # More from before it than it holds: a save that was still under way when it began.
    return until > (backup.originals or 0) or borrowed.count_originals(session) > until


def _has_newer_pictures(session: Session, moment: datetime) -> bool:
    in_use = borrowed.alert_and_trial_pictures(session) | borrowed.last_pictures_of_prints(session)
    root = get_settings().pictures_dir

    for relative in in_use:
        try:
            if (root / relative).stat().st_mtime > moment.timestamp():
                return True
        except OSError:
            continue

    return False
