"""Everything a plan rests on, to see at Accept whether it still holds."""

from sqlalchemy.orm import Session

from filamentry.planner.not_built import not_built
from filamentry.planner.plan_contracts import ChangedInput, PlanBasis, StoredPlan


def basis_now(session: Session) -> PlanBasis:
    """The version of the draft, the settings and the accepted plan; projects, slots, figures and
    prints with their state; and the stock number of every spool that was looked at, unused ones
    too, because ``spools.replace_reservations`` only checks the spools it is given."""
    not_built()


def changed_since(session: Session, plan: StoredPlan) -> tuple[ChangedInput, ...]:
    """Empty: the proposal can still be accepted. The draft goes first."""
    not_built()
