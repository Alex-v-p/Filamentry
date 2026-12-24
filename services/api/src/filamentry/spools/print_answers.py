"""What the result form of a print asks: its spools, and what the weighings say about it."""

from collections.abc import Mapping
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.spools.print_contracts import Measured, NotMeasured, PrintSpool


def spools_of_print(session: Session, attempt_id: UUID) -> tuple[PrintSpool, ...]:
    """Every spool that was in a slot the print used, in the order they joined."""
    raise NotImplementedError


def measured_by_weighing(
    session: Session, attempt_id: UUID
) -> Mapping[UUID, Measured | NotMeasured]:
    """Per spool of the print, what the first weighing after its end says that it used."""
    raise NotImplementedError


def used_before_weighing(session: Session, attempt_id: UUID, spool_id: UUID) -> Decimal | None:
    """ "It had used 4 g by then": what the last weighing during the print showed.

    None when nobody can tell: the amount before wasn't reliable, or another unconfirmed print used
    the spool too.
    """
    raise NotImplementedError
