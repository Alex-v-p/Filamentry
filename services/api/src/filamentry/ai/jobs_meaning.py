"""Background work for search by meaning."""

from filamentry.ai import meaning
from filamentry.core.jobs import JobRegistry, LoopTask

COMPARE_INTERVAL_S = 30


def register(registry: JobRegistry) -> None:
    registry.loop(LoopTask("ai.meaning", COMPARE_INTERVAL_S, meaning.compare))
