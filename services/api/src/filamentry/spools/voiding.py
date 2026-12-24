"""Taking back everything that a print booked, and moving usage to another spool."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.spools.contracts import SettlementResult
from filamentry.spools.print_contracts import UsageMove, VoidedUsage, VoidReason


def void_usage(
    session: Session, attempt_id: UUID, request_key: str, *, because: VoidReason
) -> VoidedUsage:
    """Nothing is confirmed any more: the grams go back, and the print holds its spools again.

    The reservations of its planned run wait for usage again; ``unlink_run`` gives them back to the
    plate. Repeating it changes nothing. Writes no history: the caller's entry about the merge, the
    removal or the undo says it.
    """
    raise NotImplementedError


def move_usage(
    session: Session, actor: Actor, moves: Sequence[UsageMove], request_key: str
) -> list[SettlementResult]:
    """Confirmed prints were charged to the wrong spool: all of them move, or none (H33.7).

    A line with unknown grams moves along and stays unknown. One history entry per print.
    """
    raise NotImplementedError
