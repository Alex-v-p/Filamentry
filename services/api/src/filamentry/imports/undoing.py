"""Undoing entries of the imports module from the history (``core/undo.py``)."""

from filamentry.core.undo import UndoRegistry


def register(registry: UndoRegistry) -> None:
    """Adds what can be undone from the history. Nothing yet."""
