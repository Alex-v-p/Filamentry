"""Background work for questions."""

from filamentry.ai import ask, runs
from filamentry.ai.contracts import Feature
from filamentry.core.jobs import JobRegistry, Lane


def register(registry: JobRegistry) -> None:
    registry.handler(runs.JOB_KIND[Feature.ASK], ask.execute, Lane.ASK)
