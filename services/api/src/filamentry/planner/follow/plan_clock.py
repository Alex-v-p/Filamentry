"""On which clock a plan was made (docs/design/D9.md, "Which clock").

While the recorded demo is the printer source a plan has the times of the recording, and with every
other source the real ones. Times of the two are never compared or subtracted.

It stands in the facts of the first cause, so a copy of the plan has it too. A plan from before it
was written down has no clock here. Nobody can tell then, so it goes on as if nothing changed.
"""

from collections.abc import Sequence
from dataclasses import replace
from enum import StrEnum

from filamentry.planner.plan_contracts import Cause, NewPlan
from filamentry.printer.contracts import SourceKind

_CLOCK = "clock"
# In the facts of the first cause, for a page that compares the plan with the one before it.
COMPARES_TWO_CLOCKS = "compares_two_clocks"


class PlanClock(StrEnum):
    REAL = "real"
    RECORDING = "recording"


def clock_of_source(kind: SourceKind) -> PlanClock:
    return PlanClock.RECORDING if kind is SourceKind.DEMO else PlanClock.REAL


def with_clock(causes: Sequence[Cause], kind: SourceKind) -> tuple[Cause, ...]:
    if not causes:
        return ()

    first, *others = causes
    facts = {**first.facts, _CLOCK: clock_of_source(kind).value}

    return (replace(first, facts=facts), *others)


def clock_of_plan(plan: NewPlan) -> PlanClock | None:
    """None: unknown."""
    # A plan of nothing but samples is only made while the recorded demo is the source.
    if plan.is_demo:
        return PlanClock.RECORDING

    stored = plan.causes[0].facts.get(_CLOCK) if plan.causes else None

    return None if stored is None else PlanClock(stored)


def is_on_other_clock(plan: NewPlan, kind: SourceKind) -> bool:
    """Whether the source is one with another clock than when the plan was made."""
    return clock_of_plan(plan) not in (None, clock_of_source(kind))


def are_on_two_clocks(one: NewPlan, other: NewPlan) -> bool:
    return len({clock_of_plan(one), clock_of_plan(other)} - {None}) > 1
