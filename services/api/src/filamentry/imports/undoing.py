"""Undoing entries of the imports module from the history (``core/undo.py``)."""

from filamentry.core.undo import UndoRegistry
from filamentry.imports import plate_contents


def register(registry: UndoRegistry) -> None:
    """Adds what can be undone from the history: so far only what is on a plate."""
    registry.add(plate_contents.UNDOABLE_ACTIONS, plate_contents.UNDO_HANDLER)
