"""Writing down how a restore or a backup ended. Only the scripts on the server cause these."""

from datetime import datetime

from sqlalchemy import text
from sqlalchemy.orm import Session

from filamentry.auth import service as auth
from filamentry.core.clock import utc_now
from filamentry.storage import borrowed, history
from filamentry.storage.backups import is_script_running
from filamentry.storage.contracts import RestoreOutcome, RestoreProblem
from filamentry.storage.models import Restore


def is_halfway(session: Session) -> bool:
    """Whether a restore broke off and nobody finished or undid it. Backups are refused until then.

    The databases that ``scripts/restore`` uses tell it: see restore_state in
    ``scripts/backup-tools.sh``.
    """
    if is_script_running():
        return False

    is_found: bool = session.execute(
        text(
            "SELECT count(*) > 0 FROM pg_database WHERE datname IN "
            "(current_database() || '_previous', current_database() || '_restoring')"
        )
    ).scalar_one()

    return is_found


def note_restored(
    session: Session, backup_name: str, backup_at: datetime, *, replaces_other_data: bool = False
) -> None:
    """In the database that was brought back: ends the sessions, tells sign-in and the history."""
    now = utc_now()
    # An original that was deleted then can have been added again since. The replaced data, which is
    # kept for a while, still names it.
    borrowed.stop_removing_originals(session)
    session.add(
        Restore(
            backup_name=backup_name,
            backup_at=backup_at,
            ended_at=now,
            outcome=RestoreOutcome.RESTORED,
        )
    )
    auth.note_restore(session, backup_at)
    history.restored(session, backup_at, now, replaces_other_data=replaces_other_data)


def note_stopped(
    session: Session, backup_name: str, backup_at: datetime | None, problem: RestoreProblem
) -> None:
    """In the present data, which stays in use."""
    session.add(
        Restore(
            backup_name=backup_name,
            backup_at=backup_at,
            ended_at=utc_now(),
            outcome=RestoreOutcome.STOPPED,
            problem=problem,
        )
    )
    history.restore_stopped(session, backup_name, backup_at, problem)
