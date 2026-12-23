"""Background work of the imports module."""

from filamentry.core.jobs import JobRegistry


def register(registry: JobRegistry) -> None:
    """Adds this module's job handlers and loops. Nothing yet."""
