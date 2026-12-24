"""Public functions of the planner module. Other modules call these, never the tables.

Without a schedule: what a model needs, and whether the spools there are can print one copy of it.
The rule itself is in ``material_check``; here is what it goes by, read once for all models.
"""

import time
from collections.abc import Sequence
from functools import cached_property
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.planner.contracts import MaterialVerdict, ModelNeeds, PlanFacts
from filamentry.planner.engine.meter import Meter
from filamentry.planner.material_check import judge, ran_out
from filamentry.planner.needs import model_needs
from filamentry.planner.shelf import Shelf

__all__ = [
    "CHECK_ALL_WITHIN_S",
    "SpoolCheck",
    "check_models",
    "check_needs",
    "model_needs",
    "plan_facts",
]

# The page waits 15 s for an answer (D0). The rest of that is for reading and writing it.
CHECK_ALL_WITHIN_S = 10.0
# One hard model may not take the time of all others.
_LEAST_PER_MODEL_S = 1.0
# Only the clock ends a check.
_STEPS = 10**9


def plan_facts(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, PlanFacts]:
    """What the accepted plan says per model. Empty until the planner has plans."""
    return {}


# --- The check ------------------------------------------------------------------------------------


def check_models(
    session: Session, model_ids: Sequence[UUID], *, loaded_only: bool
) -> dict[UUID, MaterialVerdict]:
    """Whether one copy of each model can be printed with what is free on the spools now."""
    needs = list(model_needs(session, model_ids).values())

    return {
        verdict.model_id: verdict
        for verdict in check_needs(session, needs, loaded_only=loaded_only)
    }


def check_needs(
    session: Session, needs: Sequence[ModelNeeds], *, loaded_only: bool
) -> list[MaterialVerdict]:
    """For a request with one question. Others keep one ``SpoolCheck`` for all of them."""
    return SpoolCheck(session).verdicts(needs, loaded_only=loaded_only)


class SpoolCheck:
    """Checks models against the spools, for all questions of one request.

    The spools are read once, and the time limit is for everything together: it starts when this
    is made. When it is up, only the models that were not done yet can't be told.
    """

    def __init__(self, session: Session) -> None:
        self._session = session
        self._stop_at = time.monotonic() + CHECK_ALL_WITHIN_S

    @cached_property
    def _shelf(self) -> Shelf:
        return Shelf(self._session)

    def verdicts(self, needs: Sequence[ModelNeeds], *, loaded_only: bool) -> list[MaterialVerdict]:
        """One verdict per question, in the same order.

        Every question is about these spools alone: what one model takes isn't kept from the next.
        """
        if not needs:
            return []

        left_s = max(self._stop_at - time.monotonic(), 0)
        per_model_s = max(left_s / len(needs), _LEAST_PER_MODEL_S)
        verdicts: dict[int, MaterialVerdict] = {}

        # The small ones first, so that a hard one never keeps them waiting.
        for index in sorted(range(len(needs)), key=lambda one: len(needs[one].plates)):
            asked = needs[index]
            now = time.monotonic()

            if now >= self._stop_at:
                verdicts[index] = ran_out(asked)
                continue

            stop_at = min(now + per_model_s, self._stop_at)
            meter = Meter(_STEPS, clock=time.monotonic, stop_at=stop_at)
            on_hand = self._shelf.on_hand(for_sample=asked.is_demo, loaded_only=loaded_only)
            verdicts[index] = judge(asked, on_hand, meter)

        return [verdicts[index] for index in range(len(needs))]
