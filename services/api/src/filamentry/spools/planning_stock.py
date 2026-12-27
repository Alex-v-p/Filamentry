"""What a new plan may use of every spool, as if the prints it plans again gave back what they hold.

PL4 builds it, in the only module that knows what is held. The planner never works out free grams
itself.
"""

from collections.abc import Collection
from dataclasses import dataclass
from enum import StrEnum
from typing import NoReturn
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.errors import DomainError
from filamentry.core.quantities import Grams


class WhyNotNew(StrEnum):
    """Why nothing new may be planned on a spool, however much is on it."""

    IN_USE = "in_use"  # by a print outside the plan, without a current estimate
    NOT_WEIGHED = "not_weighed"
    USED_UP = "used_up"


@dataclass(frozen=True)
class HeldForRun:
    planned_run_id: UUID
    channel: int | None
    grams: Grams


@dataclass(frozen=True)
class PlanningStock:
    # For everything in the new plan together. None: nobody knows how much is on it.
    available_g: Grams | None
    # At most this for lines that weren't held here. None: no extra limit. A print outside the plan
    # that uses this spool sets it. It never grows because a print leaves the spool: what that
    # leaves behind isn't sure until the print outside the plan is settled.
    new_g: Grams | None
    # What each of the prints that are planned again holds here now.
    held: tuple[HeldForRun, ...]
    # ``SpoolStock.stock_revision``, for ``replace_reservations``. Also of a spool the plan doesn't
    # use: more on it could have given another plan.
    revision: int
    why_not_new: WhyNotNew | None


class _NotBuiltYetError(DomainError):
    status = 501
    code = "not_built_yet"
    title = "This isn't available yet"


def stock_for_plan(
    session: Session, *, planned_runs: Collection[UUID]
) -> dict[UUID, PlanningStock]:
    """Every spool that isn't used up, sample spools too. ``planned_runs``: the prints that are
    planned again, so those that haven't started."""
    _not_built()


def _not_built() -> NoReturn:
    raise _NotBuiltYetError("What a plan may use of a spool isn't worked out yet.")
