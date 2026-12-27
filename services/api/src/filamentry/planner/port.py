"""The planner behind ``core/plan_port.py``, for ``printer`` and ``imports``.

It answers "no plan" until PL7 fills it in. It reads the accepted plan and its forecast, takes no
lock, and never calculates a plan.
"""

from filamentry.core.plan_port import NoPlan


class PlannerPort(NoPlan):
    """Each answer that is built replaces the one of ``NoPlan``."""
