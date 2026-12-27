"""The job that calculates: the solver in its own process, which can be stopped."""

from typing import Any

from filamentry.core.jobs import JobContext
from filamentry.planner.not_built import not_built

CALCULATE_JOB = "planner.calculate"


def calculate_job(context: JobContext, payload: dict[str, Any]) -> None:
    """``payload`` names the ``CalculationRow``. Safe to run twice: after an outage or a restart it
    starts again, and the accepted plan is untouched. Nothing puts it in the queue yet."""
    not_built()
