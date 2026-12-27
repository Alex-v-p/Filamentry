"""What the page says about backups: which are good, what changed since, and what a restore undid.

The rules are in docs/design/D9.md, "Backup". Facts only: the page makes the words.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.settings import get_settings
from filamentry.storage import borrowed, history, restores
from filamentry.storage.backups import NAME_LENGTH, can_read_folder, list_backups, time_of
from filamentry.storage.contracts import Backup, BackupState, RestoreOutcome, StoredKind, Whose
from filamentry.storage.models import Restore
from filamentry.storage.whose import (
    PresentData,
    changes_since,
    left_behind_at,
    present_data,
    was_brought_back_by,
    whose,
)

MOST_CHOICES = 3
# One this new is the safety copy that the owner makes just before a restore.
SAFETY_COPY_AGE = timedelta(hours=1)


@dataclass(frozen=True)
class BackupChoice:
    """One of the backups under "Go back to"."""

    backup: Backup
    whose: Whose
    # None for one that isn't yours: it holds another history than the present data.
    changes_since: int | None
    # The restore after which the present data went on without this backup.
    made_before_restore_at: datetime | None
    is_suggested: bool


@dataclass(frozen=True)
class BackupFacts:
    good_count: int
    # Of all good ones together. None: at least one doesn't tell its size.
    good_size_bytes: int | None
    # How many of the good ones hold other data. Apart from their number and size, those only show
    # as a choice.
    other_data_count: int
    is_running: bool
    # False: the folder is closed to the app.
    can_read_folder: bool
    is_restore_halfway: bool
    # Also when it failed, or still runs.
    last_try: Backup | None
    # The good one that the table and the note go by.
    last_good: Backup | None
    # Set when there are good ones of this data, but all from before a restore: the time of that
    # restore, since when nothing is in a backup.
    none_since_restore_at: datetime | None
    # Per row that a backup holds: whether something came since. Empty without a good one.
    # None: unknown.
    newer_changes: dict[StoredKind, bool | None]
    choices: tuple[BackupChoice, ...]
    # Models that the owner added since the last good backup, or at all without one.
    own_models_since: int
    last_restore: Restore | None
    # The last restore stopped, and no backup or restore came after it.
    shows_stopped_restore: bool


def facts(session: Session) -> BackupFacts:
    backups = list_backups()
    present = present_data(session)
    last_restore = session.scalars(
        select(Restore).order_by(Restore.ended_at.desc(), Restore.id).limit(1)
    ).first()

    good = [backup for backup in backups if backup.state is BackupState.GOOD]
    of_other_data = [backup for backup in good if whose(backup, present) is Whose.OTHER_DATA]
    of_this_data = [backup for backup in backups if whose(backup, present) is not Whose.OTHER_DATA]
    last_try = _last_try(of_this_data, history.failure_without_result(session))
    last_good = next((one for one in good if whose(one, present) is Whose.YOURS), None)

    return BackupFacts(
        good_count=len(good),
        good_size_bytes=_size_together(good),
        other_data_count=len(of_other_data),
        is_running=any(backup.state is BackupState.RUNNING for backup in backups),
        can_read_folder=can_read_folder(),
        is_restore_halfway=restores.is_halfway(session),
        last_try=last_try,
        last_good=last_good,
        none_since_restore_at=None if last_good else _last_left_behind_at(good, present),
        newer_changes=_newer_changes(session, last_good, present),
        choices=_choices(good, present),
        own_models_since=borrowed.count_own_models(
            session, since=time_of(last_good) if last_good else None
        ),
        last_restore=last_restore,
        shows_stopped_restore=(
            last_restore is not None
            and last_restore.outcome == RestoreOutcome.STOPPED
            and not _was_tried_after([last_try, *of_this_data], last_restore.ended_at)
        ),
    )


def _size_together(backups: Sequence[Backup]) -> int | None:
    total = 0

    for backup in backups:
        if backup.size_bytes is None:
            return None

        total += backup.size_bytes

    return total


def _last_left_behind_at(good: Sequence[Backup], present: PresentData) -> datetime | None:
    moments = [
        left_behind_at(backup, present)
        for backup in good
        if whose(backup, present) is Whose.BEFORE_RESTORE
    ]

    return max((moment for moment in moments if moment is not None), default=None)


def _was_tried_after(tries: Sequence[Backup | None], moment: datetime) -> bool:
    return any(one is not None and one.at is not None and one.at > moment for one in tries)


def _last_try(backups: Sequence[Backup], failure: Backup | None) -> Backup | None:
    """The newest of the folders, or a ``failure`` after it that left no result in one."""
    newest = backups[0] if backups else None

    if newest is None or failure is None or failure.at is None:
        return newest or failure

    if newest.at is None:
        # A folder without a result only has its name, which is its time up to the minute.
        is_later = failure.name >= newest.name[:NAME_LENGTH]
    else:
        is_later = failure.at > newest.at

    return failure if is_later else newest


def _choices(good: Sequence[Backup], present: PresentData) -> tuple[BackupChoice, ...]:
    own = [backup for backup in good if whose(backup, present) is not Whose.OTHER_DATA]
    others = [backup for backup in good if whose(backup, present) is Whose.OTHER_DATA]
    restored = _last_brought_back(good, present)
    shown = own[:MOST_CHOICES]

    # The backup that was put back is always there: it may be the only one of this history.
    if restored is not None and restored not in shown:
        shown[-1] = restored

    shown += others[: MOST_CHOICES - len(shown)]

    if own:
        suggested = _suggested(
            [backup for backup in shown if whose(backup, present) is Whose.YOURS], restored
        )
    else:
        suggested = others[0] if others else None

    return tuple(
        BackupChoice(
            backup=backup,
            whose=whose(backup, present),
            changes_since=changes_since(backup, present),
            made_before_restore_at=(
                left_behind_at(backup, present)
                if whose(backup, present) is Whose.BEFORE_RESTORE
                else None
            ),
            is_suggested=backup is suggested,
        )
        for backup in shown
    )


def _last_brought_back(good: Sequence[Backup], present: PresentData) -> Backup | None:
    if not present.restores:
        return None

    newest = present.restores[0]

    return next((backup for backup in good if was_brought_back_by(newest, backup)), None)


def _suggested(backups: Sequence[Backup], restored: Backup | None) -> Backup | None:
    """Of those that are yours."""
    if not backups:
        return None

    newest = backups[0]
    is_new = utc_now() - time_of(newest) < SAFETY_COPY_AGE

    # The one that was put back is what the owner chose, however new it is.
    if is_new and newest is not restored and len(backups) > 1:
        return backups[1]

    return newest


# --- "newer changes not yet" ----------------------------------------------------------------------


def _newer_changes(
    session: Session, last_good: Backup | None, present: PresentData
) -> dict[StoredKind, bool | None]:
    if last_good is None:
        return {}

    return {
        StoredKind.ORIGINALS: _has_newer_originals(session, last_good),
        StoredKind.DATABASE: changes_since(last_good, present) != 0,
        StoredKind.PICTURES: _has_newer_pictures(session, time_of(last_good)),
    }


def _has_newer_originals(session: Session, backup: Backup) -> bool:
    until = borrowed.count_originals(session, until=time_of(backup))

    # More from before it than it holds: a save that was still under way when it began.
    return until > (backup.originals or 0) or borrowed.count_originals(session) > until


def _has_newer_pictures(session: Session, moment: datetime) -> bool | None:
    """None when one of them can't be read, and no other is newer."""
    in_use = borrowed.alert_and_trial_pictures(session) | borrowed.last_pictures_of_prints(session)
    root = get_settings().pictures_dir
    answer: bool | None = False

    for relative in in_use:
        try:
            if (root / relative).stat().st_mtime > moment.timestamp():
                return True
        except FileNotFoundError:
            continue
        except OSError:
            answer = None

    return answer
