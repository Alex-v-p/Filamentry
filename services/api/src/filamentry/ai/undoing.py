"""Undoing entries of the ai module from the history (``core/undo.py``).

The settings of AI are here, tags that AI added by itself in ``proposals``, and the settings,
switches and saved pictures of camera detection in ``detection_undo``.
"""

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import CHANGED_SINCE, ActivityEvent, Actor
from filamentry.activity.sentences import change
from filamentry.ai import detection_undo, history_text, library_changes, proposals, runs, service
from filamentry.ai.models import Controls
from filamentry.core.errors import ConflictError
from filamentry.core.undo import UndoEffect, UndoHandler, UndoRegistry


def register(registry: UndoRegistry) -> None:
    registry.add(
        ("ai.controls_changed",),
        UndoHandler(
            preview=_preview_settings,
            undo=_undo_settings,
            newer_detail=history_text.settings_lines,
        ),
    )
    registry.add(
        proposals.UNDOABLE_ACTIONS,
        UndoHandler(preview=proposals.preview_undo, undo=proposals.undo_entry),
    )
    detection_undo.register(registry)
    library_changes.register(registry)


def _preview_settings(session: Session, event_id: UUID) -> UndoEffect:
    """Leaves the settings unlocked: a save never waits for it."""
    return _effect(None, _taken_back(session, service.controls(session), event_id))


def _undo_settings(session: Session, actor: Actor, event_id: UUID) -> UndoEffect:
    """Restore the settings and the work this save stopped in the same transaction."""
    # The same lock order as a save: the settings row first.
    row = service.controls(session, lock=True)
    changes = _taken_back(session, row, event_id)

    for name, values in changes.items():
        setattr(row, name, values["to"])

    session.flush()
    entry = activity.get_event(session, event_id)
    cancelled = [UUID(run_id) for run_id in entry.facts.get("cancelled_run_ids", [])]

    if cancelled:
        runs.put_back(session, cancelled, restoring_settings=True)

    words = activity.undo_text(
        session, event_id, change=history_text.settings_changed(changes).detail
    )
    undone_id = activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="ai.controls_undone",
            target_type="ai_controls",
            target_id=None,
            sentence=words.sentence,
            detail=words.detail,
            changes=changes,
            undoes_event_id=event_id,
        ),
    )

    return _effect(undone_id, changes)


def _effect(event_id: UUID | None, changes: dict[str, Any]) -> UndoEffect:
    """With the words of the settings page: the undo window has none for these values."""
    detail = history_text.settings_changed(changes).detail

    return UndoEffect(event_id, changes, facts={"detail": detail})


def _taken_back(session: Session, row: Controls, event_id: UUID) -> dict[str, Any]:
    """The changes of this entry the other way round, or the refusal.

    One save is undone as a whole, so one value that changed since refuses all of it.
    """
    entry = activity.require_undoable(session, event_id)
    newer_changes = {
        name: change(values["to"], getattr(row, name))
        for name, values in entry.changes.items()
        if getattr(row, name) != values["to"]
    }

    if newer_changes:
        raise ConflictError(
            "This can't be undone any more.",
            code="cannot_be_undone",
            context={
                "reason": CHANGED_SINCE,
                "by_event_id": None,
                "newer_changes": newer_changes,
            },
        )

    return {name: change(values["to"], values["from"]) for name, values in entry.changes.items()}
