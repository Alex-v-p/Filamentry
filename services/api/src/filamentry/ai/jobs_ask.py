"""Background work for questions, and for the changes that came of them."""

from filamentry.ai import ask, library_changes, runs
from filamentry.ai.contracts import Feature
from filamentry.core.jobs import JobRegistry, Lane, LoopTask

END_CHANGES_INTERVAL_S = 300


def register(registry: JobRegistry) -> None:
    registry.handler(runs.JOB_KIND[Feature.ASK], ask.execute, Lane.ASK)
    registry.loop(LoopTask("ai.changes", END_CHANGES_INTERVAL_S, library_changes.end_old_changes))
