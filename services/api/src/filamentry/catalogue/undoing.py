"""Undoing entries of the library from the history (``core/undo.py``)."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, Actor
from filamentry.catalogue import removal
from filamentry.core.undo import UndoEffect, UndoHandler, UndoRegistry

UNDOABLE_ACTIONS = (
    "collection.added",
    "collection.deleted",
    "collection.merged",
    "collection.renamed",
    "file.renamed",
    "model.archived",
    "model.cover_chosen",
    "model.favourited",
    "model.measured",
    "model.own_tags_only",
    "model.restored",
    "model.unfavourited",
    "model.updated",
    "models.archived",
    "models.collected",
    "models.favourited",
    "models.kept_apart",
    "models.linked",
    "models.restored",
    "models.tagged",
    "models.unfavourited",
    "part.added",
    "part.filaments_set",
    "part.merged",
    "part.reordered",
    "part.split",
    "part.updated",
    "parts.colours_matched",
    "parts.edited",
    "revision.added",
    "revision.fit_recorded",
    "revision.measured",
    "revision.preferred",
    "revision.unit_set",
    "revision.unpreferred",
    "revision.updated",
    "saved_search.added",
    "saved_search.changed",
    "saved_search.deleted",
    "saved_search.renamed",
    "source.marked",
    "source.updated",
    "tag.accepted",
    "tag.added",
    "tag.created",
    "tag.deleted",
    "tag.kept",
    "tag.locked",
    "tag.merged",
    "tag.rejected",
    "tag.removed",
    "tag.renamed",
    "tag.unlocked",
)


def register(registry: UndoRegistry) -> None:
    registry.add(UNDOABLE_ACTIONS, UndoHandler(preview=_preview, undo=_undo))


def _undo(session: Session, actor: Actor, event_id: UUID) -> UndoEffect:
    undone_id = removal.undo(session, actor, event_id)

    return UndoEffect(undone_id, activity.get_event(session, undone_id).changes)


def _preview(session: Session, event_id: UUID) -> UndoEffect:
    """The undo itself, taken back, so it can't say something else than the undo."""
    savepoint = session.begin_nested()

    try:
        effect = _undo(session, OWNER, event_id)
    finally:
        savepoint.rollback()

    return UndoEffect(None, effect.changes)
