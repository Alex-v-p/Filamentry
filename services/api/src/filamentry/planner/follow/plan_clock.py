"""On which clock a plan was made (docs/design/D9.md, "Which clock").

While the recorded demo is the printer source a plan has the times of the recording, and with every
other source the real ones. Times of the two are never compared or subtracted.

It stands in the facts of the first cause, so a copy of the plan has it too. For an accepted plan
from before it was written down it follows from the times. Where nobody can tell, the plan goes on
as if nothing changed.
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta
from enum import StrEnum

from filamentry.planner.plan_contracts import Cause, NewPlan, StoredPlan
from filamentry.printer.contracts import SourceKind

_CLOCK = "clock"
# In the facts of the first cause, for a page that compares the plan with the one before it.
COMPARES_TWO_CLOCKS = "compares_two_clocks"
# Accepting comes a moment after the look at the clock, so a start just before it says nothing. The
# recording is months away from every real plan.
_SURELY_BEFORE = timedelta(days=1)


class PlanClock(StrEnum):
    REAL = "real"
    RECORDING = "recording"


def clock_of_source(kind: SourceKind) -> PlanClock:
    return PlanClock.RECORDING if kind is SourceKind.DEMO else PlanClock.REAL


def with_clock(
    causes: Sequence[Cause], kind: SourceKind, accepted: NewPlan | None = None
) -> tuple[Cause, ...]:
    """The causes of a plan that is made with this source. ``accepted``: the plan it is shown
    beside, whose times may not be subtracted when they are on the other clock."""
    if not causes:
        return ()

    first, *others = causes
    facts = {**first.facts, _CLOCK: clock_of_source(kind).value}

    if accepted is not None and is_on_other_clock(accepted, kind):
        facts[COMPARES_TWO_CLOCKS] = True

    return (replace(first, facts=facts), *others)


def clock_of_plan(plan: NewPlan) -> PlanClock | None:
    """None: unknown."""
    # A plan of nothing but samples is only made while the recorded demo is the source.
    if plan.is_demo:
        return PlanClock.RECORDING

    stored = plan.causes[0].facts.get(_CLOCK) if plan.causes else None

    return _clock_by_its_times(plan) if stored is None else PlanClock(stored)


def _clock_by_its_times(plan: NewPlan) -> PlanClock | None:
    """``accepted_at`` is always real, and a plan whose first start has passed can't be accepted. So
    one that starts long before it was accepted has the times of the recording."""
    if not isinstance(plan, StoredPlan) or plan.accepted_at is None:
        return None

    starts = [
        run.starts_at for run in plan.runs if run.starts_at is not None and not run.had_started
    ]

    if not starts:
        return None

    is_long_before = min(starts) < plan.accepted_at - _SURELY_BEFORE

    return PlanClock.RECORDING if is_long_before else PlanClock.REAL


def is_on_other_clock(plan: NewPlan, kind: SourceKind) -> bool:
    """Whether the source is one with another clock than when the plan was made."""
    return clock_of_plan(plan) not in (None, clock_of_source(kind))


def are_on_two_clocks(one: NewPlan, other: NewPlan) -> bool:
    return len({clock_of_plan(one), clock_of_plan(other)} - {None}) > 1
