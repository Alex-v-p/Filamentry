"""The only way into the engine, for proposals, previews, nights and start now."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy.orm import Session

from filamentry.planner.contracts import PlannerValues
from filamentry.planner.engine.types import PlanningProblem
from filamentry.planner.not_built import not_built
from filamentry.planner.plan_contracts import NightSwitches
from filamentry.planner.schemas_draft import DraftChange


def build_problem(
    session: Session,
    moment: datetime,
    *,
    changes: Sequence[DraftChange] = (),
    settings: PlannerValues | None = None,
    night_switches: NightSwitches | None = None,
) -> PlanningProblem:
    """The accepted plan plus the whole draft, plus ``changes`` that aren't stored.

    ``settings`` None: the saved ones. The identifiers in the problem are those of the planned
    prints and spools. ``Rules.leftovers_first`` comes from ``preferences.leftovers_go_first`` with
    the ``settings_version`` of the accepted plan.
    """
    not_built()
