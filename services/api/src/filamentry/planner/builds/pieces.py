"""Which project a printed piece counts for. Never more than one."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.planner.not_built import not_built
from filamentry.planner.plan_contracts import PrintedBefore
from filamentry.planner.schemas_builds import PieceMove, PiecesChanged, PiecesFailed
from filamentry.planner.schemas_calculate import PrintedBeforeQuestion


def printed_before(session: Session, project_ids: Sequence[UUID]) -> list[PrintedBeforeQuestion]:
    """What still has to be asked, without pieces that count elsewhere."""
    not_built()


def take_printed_before(session: Session, answers: Sequence[PrintedBefore]) -> None:
    """For accepting, in its transaction: stores the answers and takes the pieces.

    ConflictError ``pieces_taken`` when there are fewer now than the owner saw.
    """
    not_built()


def move_spare(session: Session, actor: Actor, move: PieceMove) -> PiecesChanged:
    not_built()


def mark_failed(session: Session, actor: Actor, failed: PiecesFailed) -> PiecesChanged:
    """Spares go first. The grams of the print stay as they are."""
    not_built()
