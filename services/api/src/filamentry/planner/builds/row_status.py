"""The status of a plate of which a print happened (D5, "Row status")."""

from collections.abc import Sequence

from filamentry.planner.builds.progress import ProjectStanding
from filamentry.planner.models import RunRow
from filamentry.planner.plan_contracts import RowStatus
from filamentry.printer.contracts import AttemptState


def status_of_print(standing: ProjectStanding, runs: Sequence[RunRow]) -> RowStatus | None:
    """Of the last try that has a print. None: nothing of it started."""
    attempts = [standing.attempts[run.id] for run in runs if run.id in standing.attempts]

    if not attempts:
        return None

    last = attempts[-1]

    if last.state is AttemptState.RUNNING:
        return RowStatus.PRINTING

    if last.attempt_id not in standing.counted.confirmed:
        return RowStatus.TO_CONFIRM

    if last.state is AttemptState.CANCELLED:
        return RowStatus.CANCELLED

    if last.state is AttemptState.FAILED:
        return RowStatus.FAILED

    is_partly_good = any(one.failed for one in last.contents)

    return RowStatus.PARTLY_GOOD if is_partly_good else RowStatus.FINISHED
