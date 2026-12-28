"""Background work for search by meaning."""

from filamentry.ai import meaning, runs
from filamentry.ai.contracts import Feature
from filamentry.core.jobs import JobRegistry, Lane, LoopTask

COMPARE_INTERVAL_S = 30


def register(registry: JobRegistry) -> None:
    registry.handler(runs.JOB_KIND[Feature.MEANING], meaning.execute, Lane.BACKGROUND, priority=1)
    registry.handler(meaning.EDIT_JOB, meaning.execute_edits, Lane.BACKGROUND, priority=-1)
    registry.loop(LoopTask("ai.meaning", COMPARE_INTERVAL_S, meaning.compare))
