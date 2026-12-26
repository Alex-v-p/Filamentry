"""What the history says about storage, in the words of docs/design/D9.md."""

from datetime import datetime

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    APP,
    ActivityEvent,
    ActivityOutcome,
    Actor,
    Wording,
)
from filamentry.activity.sentences import moment
from filamentry.core.clock import local_timezone
from filamentry.storage.contracts import BackupProblem, RestoreProblem

MB = 1_000_000

# These say nothing about the owner's data, so they never make a backup look old.
NOT_A_CHANGE = frozenset(
    {
        "backup.finished",
        "backup.failed",
        "backup.restored",
        "restore.stopped",
        "auth.signed_in",
        "auth.signed_out",
        "auth.failed",
    }
)

BACKUP_PROBLEMS = {
    BackupProblem.NO_ROOM: "The backup disk was full.",
    BackupProblem.FILE_MISSING: "A file of the library is not on the disk.",
    BackupProblem.FILE_DAMAGED: "A file was not copied correctly.",
    BackupProblem.DATABASE_COPY: "The database couldn't be copied.",
    BackupProblem.FILE_COPY: "The files couldn't be copied.",
    BackupProblem.STOPPED: "It was stopped.",
    BackupProblem.CUT_OFF: "It didn't finish.",
}

RESTORE_PROBLEMS = {
    RestoreProblem.NOT_FINISHED_BACKUP: "That backup didn't finish.",
    RestoreProblem.FILE_DAMAGED: "A file in that backup is missing or damaged.",
    RestoreProblem.NEWER_VERSION: ("This backup is from a newer version. Update Filamentry first."),
    RestoreProblem.NO_ROOM: "There isn't enough room on the disk.",
    RestoreProblem.DATABASE: "Its database couldn't be put back.",
    RestoreProblem.FILE_COPY: "Its files couldn't be put back.",
    RestoreProblem.DID_NOT_START: "Filamentry didn't start with it.",
    RestoreProblem.STOPPED: "It was stopped.",
}


def size_text(size_bytes: int) -> str:
    """``514 MB``, ``1.2 GB``: as the storage page writes sizes."""
    if size_bytes == 0:
        return "0 MB"
    if size_bytes < MB:
        return "Less than 1 MB"

    megabytes = round(size_bytes / MB)

    return f"{megabytes} MB" if megabytes < 1000 else f"{size_bytes / (1000 * MB):.1f} GB"


def _record(
    session: Session,
    action: str,
    sentence: Wording,
    detail: str,
    *,
    actor: Actor = APP,
    outcome: ActivityOutcome = ActivityOutcome.SUCCEEDED,
    dedupe_key: str | None = None,
) -> None:
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type="storage",
            target_id=None,
            sentence=sentence,
            detail=detail,
            outcome=outcome,
            dedupe_key=dedupe_key,
        ),
    )


def cleared(session: Session, actor: Actor, what: str, freed_bytes: int) -> None:
    _record(
        session,
        "storage.cleared",
        t"Cleared the {what}",
        f"{size_text(freed_bytes)} freed.",
        actor=actor,
    )


def backup_finished(session: Session, name: str, size_bytes: int) -> None:
    beginning = "Finished a"
    _record(
        session,
        "backup.finished",
        t"{beginning} backup",
        f"{size_text(size_bytes)}.",
        dedupe_key=f"backup:{name}",
    )


def backup_failed(session: Session, name: str, problem: BackupProblem) -> None:
    beginning = "Couldn't finish the"
    _record(
        session,
        "backup.failed",
        t"{beginning} backup",
        BACKUP_PROBLEMS[problem],
        outcome=ActivityOutcome.FAILED,
        dedupe_key=f"backup:{name}",
    )


def restored(
    session: Session, backup_at: datetime, at: datetime, *, replaces_other_data: bool = False
) -> None:
    """The newest entry of the history that was brought back."""
    lost = (
        "It replaced other data."
        if replaces_other_data
        else f"Changes between {_times(backup_at, at)} are not in it."
    )
    _record(
        session,
        "backup.restored",
        t"Restored from the backup of {moment(backup_at)}",
        f"{lost} Every device was signed out.",
    )


def _times(first: datetime, last: datetime) -> str:
    zone = local_timezone()
    first_local = first.astimezone(zone)
    last_local = last.astimezone(zone)

    if first_local.date() == last_local.date():
        return f"{first_local:%H:%M} and {last_local:%H:%M}"

    return f"{moment(first)} and {moment(last)}"


def restore_stopped(
    session: Session, name: str, backup_at: datetime | None, problem: RestoreProblem
) -> None:
    # The name of the folder is its date too, for a backup that can't tell its time.
    which = name if backup_at is None else moment(backup_at)
    _record(
        session,
        "restore.stopped",
        t"Stopped the restore of the backup of {which}",
        RESTORE_PROBLEMS[problem],
        outcome=ActivityOutcome.FAILED,
    )
