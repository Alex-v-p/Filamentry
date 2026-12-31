"""Background work of the activity module."""

from filamentry.core.jobs import JobRegistry


def register(registry: JobRegistry) -> None:
    """Adds this module's job handlers and loops. Nothing yet."""
