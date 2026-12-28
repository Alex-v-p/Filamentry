"""What the history says about a proposed change of the library.

The words are those of docs/design/D9.md, "proposal". The question that led to it is never named.
"""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    NO_UNDO,
    ActivityEvent,
    ActivityOutcome,
    Actor,
    LinkedItem,
    UndoRule,
    Wording,
)
from filamentry.activity.sentences import counted
from filamentry.ai import history
from filamentry.ai.contracts import ChangeSort, Feature
from filamentry.ai.models import LibraryChange, Run

# For the undo. Below, every action is written out: a test reads them from the source.
ACCEPTED = "ai.change_accepted"


def title_of(change: LibraryChange, *, collection_name: str | None, count: int) -> str:
    """As on the panel (D8, E5 and E18.10 to E18.12)."""
    models = counted(count, "model")
    is_removed = any(item["is_removed"] for item in change.items)

    match ChangeSort(change.sort):
        case ChangeSort.TAG_MODELS:
            return f'Add "{change.name}" to {models}'
        case ChangeSort.COLLECTION_MODELS if is_removed:
            return f'Take {models} out of "{collection_name}"'
        case ChangeSort.COLLECTION_MODELS:
            return f'Add {models} to "{collection_name}"'
        case ChangeSort.NEW_COLLECTION:
            return f'Create "{collection_name}" with {models}'


def _items(change: LibraryChange, collection: LinkedItem | None) -> tuple[LinkedItem, ...]:
    models = [LinkedItem("model", UUID(item["model_id"]), item["name"]) for item in change.items]

    return (
        *([collection] if collection is not None else []),
        *models,
        history.run_item(change.run_id, Feature.ASK),
    )


def accepted(
    session: Session,
    actor: Actor,
    change: LibraryChange,
    *,
    title: str,
    collection: LinkedItem | None,
) -> UUID:
    names: Sequence[str] = [item["name"] for item in change.items]

    return _record(
        session,
        actor,
        change,
        "ai.change_accepted",
        t"Accepted the proposal {title}",
        f"{', '.join(names)}.",
        collection,
        undo=UndoRule(possible=True),
    )


def turned_down(
    session: Session,
    actor: Actor,
    change: LibraryChange,
    *,
    title: str,
    collection: LinkedItem | None,
) -> UUID:
    return _record(
        session,
        actor,
        change,
        "ai.change_turned_down",
        t"Turned down the proposal {title}",
        None,
        collection,
        outcome=ActivityOutcome.REJECTED,
    )


def undone(
    session: Session, actor: Actor, change: LibraryChange, event_id: UUID, detail: str | None
) -> UUID:
    words = activity.undo_text(session, event_id, change=detail)

    return _record(
        session,
        actor,
        change,
        "ai.change_undone",
        words.sentence,
        words.detail,
        None,
        undoes_event_id=event_id,
    )


def _record(
    session: Session,
    actor: Actor,
    change: LibraryChange,
    action: str,
    sentence: Wording,
    detail: Wording | None,
    collection: LinkedItem | None,
    *,
    outcome: ActivityOutcome = ActivityOutcome.SUCCEEDED,
    undo: UndoRule = NO_UNDO,
    undoes_event_id: UUID | None = None,
) -> UUID:
    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type="ai_proposal",
            target_id=change.id,
            sentence=sentence,
            detail=detail,
            items=_items(change, collection),
            facts={"change_id": str(change.id), "sort": change.sort},
            ai=history.run_facts(session.get_one(Run, change.run_id)),
            outcome=outcome,
            undo=undo,
            undoes_event_id=undoes_event_id,
        ),
    )
