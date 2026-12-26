"""Background work of the alerts module."""

from filamentry.core.jobs import JobRegistry


def register(registry: JobRegistry) -> None:
    """Adds this module's job handlers and loops. Nothing yet."""
