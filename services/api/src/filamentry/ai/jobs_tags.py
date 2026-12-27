"""Background work for suggested tags and descriptions."""

from filamentry.ai import runs, suggestions
from filamentry.ai.contracts import Feature
from filamentry.core.jobs import JobRegistry, Lane, LoopTask

GENERATE_INTERVAL_S = 60


def register(registry: JobRegistry) -> None:
    registry.handler(runs.JOB_KIND[Feature.TAGS], suggestions.execute, Lane.BACKGROUND)
    registry.handler(runs.JOB_KIND[Feature.SUMMARIES], suggestions.execute, Lane.BACKGROUND)
    registry.loop(LoopTask("ai.generate", GENERATE_INTERVAL_S, suggestions.generate_missing))
