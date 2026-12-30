"""How long a calculation may take, and how much work it does.

The steps end a search, so the same question gives the same plan on every machine. The clock is
only for one that is much slower, and the answer then says that it was used.
"""

from filamentry.planner.engine.types import Budget

LIMIT_S = 60
LONGER_LIMIT_S = 300
PREVIEW_LIMIT_S = 10

# Leave a second for startup, checking and returning the plan. "Look longer" is explicit.
_SEARCH_S = 4.0
_STEPS = 300_000
_STEPS_LONGER = 1_500_000
_STEPS_PREVIEW = 60_000
# Three are shown. One more, because not every kind of change has a place on the page.
_CHANGES_TO_TRY = 4


def budget_for(limit_s: int) -> Budget:
    return Budget(
        max_steps=_STEPS_LONGER if limit_s > LIMIT_S else _STEPS,
        time_limit_s=float(limit_s) if limit_s > LIMIT_S else min(limit_s, _SEARCH_S),
        most_proposals=_CHANGES_TO_TRY,
    )


def nights_budget(limit_s: int) -> Budget:
    """A third of the time for each of the three plans."""
    whole = budget_for(limit_s)
    seconds = whole.time_limit_s if whole.time_limit_s is not None else limit_s

    return Budget(max_steps=whole.max_steps // 3, time_limit_s=seconds / 3, most_proposals=0)


def preview_budget() -> Budget:
    return Budget(max_steps=_STEPS_PREVIEW, time_limit_s=_SEARCH_S, most_proposals=0)
