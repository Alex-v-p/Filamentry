"""Undoing entries about camera detection from the history (``core/undo.py``)."""

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import CHANGED_SINCE, ActivityEvent, Actor
from filamentry.activity.sentences import change
from filamentry.ai import detection_history as words
from filamentry.ai import detection_settings, saved_prints
from filamentry.ai.contracts import DetectionSource
from filamentry.ai.models import DetectionSettings
from filamentry.core.errors import ConflictError
from filamentry.core.undo import UndoEffect, UndoHandler, UndoRegistry


def register(registry: UndoRegistry) -> None:
    registry.add(
        ("ai.detection_changed",),
        UndoHandler(
            preview=_preview_settings,
            undo=_undo_settings,
            newer_detail=words.settings_lines,
        ),
    )
    registry.add(
        ("detection.saving_turned_on", "detection.saving_turned_off"),
        UndoHandler(preview=_preview_saving, undo=_undo_saving),
    )


def refuse(newer_changes: Mapping[str, Any] | None = None) -> ConflictError:
    return ConflictError(
        "This can't be undone any more.",
        code="cannot_be_undone",
        context={
            "reason": CHANGED_SINCE,
            "by_event_id": None,
            "newer_changes": dict(newer_changes or {}),
        },
    )


# ── Settings and switches ───────────────────────────────────────────────────────────────────────
def _preview_settings(session: Session, event_id: UUID) -> UndoEffect:
    changes, source = _taken_back(session, detection_settings.settings(session), event_id)
    is_on = changes.get("is_on")

    # The same refusal as the undo itself, for example after the trial was deleted.
    if is_on is not None and is_on["to"] and source is not None:
        detection_settings.require_can_turn_on(session, source)

    return _settings_effect(None, changes)


def _undo_settings(session: Session, actor: Actor, event_id: UUID) -> UndoEffect:
    row = detection_settings.settings(session, lock=True)
    changes, source = _taken_back(session, row, event_id)
    is_on = changes.get("is_on")

    if is_on is not None and source is not None:
        detection_settings.set_switch(session, source, is_on=is_on["to"])

    detection_settings.apply_settings(
        row, {name: one for name, one in changes.items() if name != "is_on"}
    )
    session.flush()
    text = activity.undo_text(session, event_id, change=words.settings_words(changes).detail)
    undone_id = activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="ai.detection_undone",
            target_type="ai_detection",
            target_id=None,
            sentence=text.sentence,
            detail=text.detail,
            changes=changes,
            facts={"source": source},
            undoes_event_id=event_id,
        ),
    )

    return _settings_effect(undone_id, changes)


def _settings_effect(event_id: UUID | None, changes: dict[str, Any]) -> UndoEffect:
    return UndoEffect(event_id, changes, facts={"detail": words.settings_words(changes).detail})


def _taken_back(
    session: Session, row: DetectionSettings, event_id: UUID
) -> tuple[dict[str, Any], DetectionSource | None]:
    """The changes the other way round. One save is undone as a whole, or not at all."""
    entry = activity.require_undoable(session, event_id)
    stored = entry.facts.get("source")
    source = None if stored is None else DetectionSource(stored)

    def present(name: str) -> Any:
        if name == "is_on" and source is not None:
            return detection_settings.switch(session, source).is_on

        return getattr(row, name)

    newer_changes = {
        name: change(one["to"], present(name))
        for name, one in entry.changes.items()
        if present(name) != one["to"]
    }

    if newer_changes:
        raise refuse(newer_changes)

    changes = {name: change(one["to"], one["from"]) for name, one in entry.changes.items()}

    return changes, source


# ── Saving pictures of the next print ───────────────────────────────────────────────────────────
def _preview_saving(session: Session, event_id: UUID) -> UndoEffect:
    """Whether it can still be turned on is only judged when it is done."""
    return UndoEffect(None, _saving_taken_back(session, event_id)[1])


def _saving_taken_back(session: Session, event_id: UUID) -> tuple[UUID, dict[str, Any]]:
    entry = activity.require_undoable(session, event_id)
    saved_print_id = entry.target_id

    if saved_print_id is None:
        raise refuse()

    is_open = saved_prints.is_open(session, saved_print_id)
    was_turned_on = bool(entry.changes["saving"]["to"])

    if is_open != was_turned_on:
        raise refuse()

    return saved_print_id, {"saving": change(was_turned_on, not was_turned_on)}


def _undo_saving(session: Session, actor: Actor, event_id: UUID) -> UndoEffect:
    saved_print_id, changes = _saving_taken_back(session, event_id)

    if changes["saving"]["to"]:
        saved_prints.open_again(session, saved_print_id)
    else:
        saved_prints.close(session, saved_print_id)

    text = activity.undo_text(session, event_id)
    undone_id = activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="detection.saving_undone",
            target_type="ai_saved_print",
            target_id=saved_print_id,
            sentence=text.sentence,
            detail=text.detail,
            changes=changes,
            undoes_event_id=event_id,
        ),
    )

    return UndoEffect(undone_id, changes)
