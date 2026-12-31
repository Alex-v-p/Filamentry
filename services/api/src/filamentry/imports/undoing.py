"""Undoing entries of the imports module from the history (``core/undo.py``)."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER, Actor
from filamentry.activity.sentences import change
from filamentry.core.undo import UndoEffect, UndoHandler, UndoRegistry
from filamentry.imports import figure_answers, figure_history, figure_store, history, plate_contents
from filamentry.imports.contracts import EstimateState
from filamentry.imports.estimate_state import judge_plates
from filamentry.imports.figure_catch_up import present_states
from filamentry.imports.figure_views import questions_of
from filamentry.imports.history_format import figures
from filamentry.imports.models import Plate

_ESTIMATE_WORDS = {
    EstimateState.CURRENT: "Estimated",
    EstimateState.INCOMPLETE: "Incomplete",
    EstimateState.OLD: "Old estimate",
    EstimateState.NOT_CONFIRMED: "Not confirmed yet",
    EstimateState.COULDNT_COMPARE: "Couldn’t compare",
}


def register(registry: UndoRegistry) -> None:
    registry.add(plate_contents.UNDOABLE_ACTIONS, plate_contents.UNDO_HANDLER)
    registry.add(
        ("estimate.set", "estimate.confirmed", "plate.project_chosen", "plate.project_replaced"),
        UndoHandler(
            preview=_preview_figures,
            undo=_undo_figures,
            supports_entry=lambda entry: figure_history.TASK in entry.facts,
        ),
    )


def _undo_figures(session: Session, actor: Actor, event_id: UUID) -> UndoEffect:
    act = figure_history.undoable(session, event_id)
    figure_store.lock_plates(session, act.plate_ids)
    before = _plate_values(session, act.plate_ids)
    undone_id = figure_answers.undo_event(session, actor, event_id)
    after = _plate_values(session, act.plate_ids)

    changes = {
        field: change(f"{name}: {old}", after[field][1])
        for field, (name, old) in before.items()
        if old != after[field][1]
    }

    return UndoEffect(undone_id, changes)


def _preview_figures(session: Session, event_id: UUID) -> UndoEffect:
    savepoint = session.begin_nested()

    try:
        effect = _undo_figures(session, OWNER, event_id)
    finally:
        savepoint.rollback()

    return UndoEffect(None, effect.changes)


def _plate_values(session: Session, plate_ids: Sequence[UUID]) -> dict[str, tuple[str, str]]:
    """The project choice and the estimate in use as they appear to the owner."""
    plates = session.scalars(
        select(Plate).where(Plate.id.in_(plate_ids)).order_by(Plate.position, Plate.id)
    ).all()
    states = present_states(session, plate_ids)
    estimates = judge_plates(session, plate_ids, states)
    values = {}

    for plate in plates:
        name = history.plate_item(plate).name or "Plate"
        state = states[plate.id]
        project = "No project"
        if state.project is not None:
            file = figure_history.file_item(session, UUID(state.project.file.file))
            project = file.name or "Unknown file"

        if questions_of(plate.id, state):
            project += " (choose your project)"

        estimate = estimates.get(plate.id)
        shown = (
            f"{_ESTIMATE_WORDS[estimate.state]}, {figures(estimate.estimate)}"
            if estimate is not None
            else "No estimate yet"
        )
        values[f"project:{plate.id}"] = (name, project)
        values[f"estimate:{plate.id}"] = (name, shown)

    return values
