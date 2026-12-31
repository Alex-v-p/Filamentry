"""Undoing entries about spools from the history (``core/undo.py``)."""

from filamentry.core.undo import UndoEffect, UndoHandler, UndoRegistry
from filamentry.filament import actions
from filamentry.filament.schemas_actions import UndoResult

# What ``spools`` can take back, and a print that was saved with a weighing. The entry of any other
# confirmed print has no undo in the history.
UNDOABLE_ACTIONS = (
    "ledger.adjusted",
    "ledger.consumed",
    "ledger.corrected",
    "slot.assigned",
    "slot.cleared",
    "slot.kept",
    "spool.added",
    "spool.amount_estimated",
    "spool.restored",
    "spool.retired",
    "spool.tare_corrected",
    "spool.updated",
    "spool.weighed",
)


def register(registry: UndoRegistry) -> None:
    registry.add(
        UNDOABLE_ACTIONS,
        UndoHandler(
            preview=lambda session, event_id: _effect(actions.preview_undo(session, [event_id])),
            undo=lambda session, actor, event_id: _effect(actions.undo(session, actor, [event_id])),
        ),
    )


def _effect(result: UndoResult) -> UndoEffect:
    """An undo can change several spools, so the amounts are facts, one per spool."""
    return UndoEffect(
        event_id=next(iter(result.event_ids), None),
        changes={},
        facts=result.model_dump(mode="json", include={"amounts", "back_in_slot"}),
    )
