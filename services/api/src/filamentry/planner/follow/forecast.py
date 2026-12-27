"""When the plates of the accepted plan print, as it looks now.

Order and spools are fixed. The times follow from the end of the running print, with the engine's
calendar and swap rule and without the solver. Nothing is stored.
"""

from collections.abc import Sequence

from sqlalchemy.orm import Session

from filamentry.planner.not_built import not_built
from filamentry.planner.plan_contracts import ExtraPrint, Forecast


def forecast(session: Session, *, first: Sequence[ExtraPrint] = ()) -> Forecast | None:
    """None: there is no accepted plan. ``first``: prints that would go before the next plate, to
    see how much they delay the plan."""
    not_built()
