"""Background work of the demo module."""

from filamentry.core.jobs import JobRegistry
from filamentry.demo.loading import LOAD_JOB, load_job


def register(registry: JobRegistry) -> None:
    """Adds this module's job handlers and loops."""
    registry.handler(LOAD_JOB, load_job)
