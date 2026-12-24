"""What went on and off one spool (H40)."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.spools.history_contracts import HistoryLine


def spool_history(
    session: Session, spool_id: UUID, *, limit: int, offset: int
) -> tuple[list[HistoryLine], int]:
    """One page, newest first, and the number of lines. Prints that wait stand on top."""
    raise NotImplementedError
