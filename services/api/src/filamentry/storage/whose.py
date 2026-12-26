"""Whose data a backup holds (docs/design/D9.md, "A backup of other data").

Every set of data has a random mark, made by the migration that adds its table: before Filamentry
starts for the first time, and by one migrator at a time. A backup holds it, and a restore brings it
back. It is only compared: never shown, and never logged.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.storage import history
from filamentry.storage.contracts import Backup, BackupState, RestoreOutcome, Whose
from filamentry.storage.models import DataMark, Restore


@dataclass(frozen=True)
class PresentData:
    """What a backup is compared with."""

    mark: str | None = field(repr=False)
    # How many entries its history has, without those that say nothing about the owner's data.
    entries: int
    # The good restores that this data went through, newest first.
    restores: Sequence[Restore]


def read_mark(session: Session) -> str | None:
    mark = session.scalars(select(DataMark.mark)).one_or_none()

    return str(mark) if mark else None


def present_data(session: Session) -> PresentData:
    restores = session.scalars(
        select(Restore)
        .where(Restore.outcome == RestoreOutcome.RESTORED)
        .order_by(Restore.ended_at.desc(), Restore.id)
    )

    return PresentData(
        mark=read_mark(session),
        entries=activity.count_entries(session, without_actions=history.NOT_A_CHANGE),
        restores=restores.all(),
    )


def whose(backup: Backup, present: PresentData) -> Whose:
    """The first rule that applies counts."""
    is_good = backup.state is BackupState.GOOD

    if any(was_brought_back_by(restore, backup) for restore in present.restores):
        return Whose.YOURS

    if backup.mark is None:
        # Nothing proves that it is yours. A failure is told all the same, so that none is hidden.
        return Whose.OTHER_DATA if is_good else Whose.YOURS

    if backup.mark != present.mark:
        return Whose.OTHER_DATA

    if left_behind_at(backup, present) is not None:
        return Whose.BEFORE_RESTORE

    # Entries are never deleted, so this data never had that many. It went on on another server.
    if is_good and backup.entries is not None and backup.entries > present.entries:
        return Whose.OTHER_DATA

    return Whose.YOURS


def was_brought_back_by(restore: Restore, backup: Backup) -> bool:
    # Another server can have a backup with the same name, but not of the same moment.
    return restore.backup_name == backup.name and restore.backup_at == backup.at


def left_behind_at(backup: Backup, present: PresentData) -> datetime | None:
    """When a restore of an older backup made this one part of another history."""
    if backup.at is None:
        return None

    for restore in present.restores:
        if restore.backup_at is not None and restore.backup_at < backup.at < restore.ended_at:
            return restore.ended_at

    return None


def changes_since(backup: Backup, present: PresentData) -> int | None:
    """Exact, whatever time the entries show. None when nothing true can be said about it."""
    if backup.entries is None or whose(backup, present) is not Whose.YOURS:
        return None

    changes = present.entries - backup.entries

    return changes if changes >= 0 else None
