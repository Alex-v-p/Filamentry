"""How this module's history entries are written: what they link to and what an undo depends on.

The words are in ``history_text.py``. What AI did or made is always a real record, also about a
sample model (D8, "Samples beside your own"); the sample AI shows from ``ai``. Only what was seen on
a recorded print is a sample.
"""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    ActivityEntry,
    ActivityFilter,
    ActorType,
    LinkedItem,
    Sentence,
    TextPart,
    UndoRule,
    Wording,
)
from filamentry.activity.sentences import SENTENCE_LIMIT, write
from filamentry.ai.contracts import Feature
from filamentry.ai.history_text import TASKS, Words
from filamentry.ai.models import Run
from filamentry.core.errors import NotFoundError
from filamentry.library import service as library

_WHO = {
    ActorType.OWNER: "You",
    ActorType.AI: "AI",
    ActorType.APP: "Filamentry",
    ActorType.CONNECTOR: "The printer",
}

# --- The values that entries change, and that an undo needs unchanged ---------------------------


def setting_value(name: str) -> str:
    return f"setting:ai.{name}"


def summary_value(model_id: UUID) -> str:
    """The accepted summary, which this module keeps itself."""
    return f"model.summary:{model_id}"


def while_unchanged(values: Sequence[str]) -> UndoRule:
    """Can be undone as long as these are still what the entry made of them."""
    return UndoRule(possible=True, depends_on=tuple(values))


def changed(values: Sequence[str]) -> dict[str, str]:
    """The ``ends_undo`` of an entry that gives these a new value."""
    return dict.fromkeys(values, CHANGED_SINCE)


# --- What an entry links to ---------------------------------------------------------------------


def model_item(session: Session, model_id: UUID, name_before: str | None = None) -> LinkedItem:
    """The model by the name it has now, or the last one known when it is gone."""
    try:
        name: str | None = library.model_context(session, model_id).name
    except NotFoundError:
        name = name_before

    return LinkedItem("model", model_id, name)


def run_item(run_id: UUID, feature: Feature) -> LinkedItem:
    return LinkedItem("ai_run", run_id, TASKS[feature])


def with_own_words(actor_type: ActorType, item: LinkedItem, words: Words) -> LinkedItem:
    """The item with the sentence for its own history: "You accepted the description"."""
    return LinkedItem(
        item.kind,
        item.id,
        item.name,
        item.code,
        sentence=own_sentence(actor_type, words.in_model or words.sentence),
        detail=words.detail,
    )


def own_sentence(actor_type: ActorType, sentence: Wording) -> Sentence:
    first, *others = write(sentence, SENTENCE_LIMIT).parts
    assert isinstance(first, TextPart)  # noqa: S101 - every sentence starts with its verb
    verb = f"{first.text[:1].lower()}{first.text[1:]}"

    return Sentence((TextPart(f"{_WHO[actor_type]} {verb}"), *others))


def is_for_several_models(session: Session, correlation_id: str) -> bool:
    """Whether one request asked about more than one model, so that its title has only a number."""
    number = session.scalar(
        select(func.count(Run.model_id.distinct())).where(Run.correlation_id == correlation_id)
    )

    return (number or 0) > 1


# --- Facts about a run --------------------------------------------------------------------------


def run_facts(run: Run) -> dict[str, Any]:
    return {
        "capability": run.feature,
        "model": run.model_name,
        "sample": run.sample,
        "run_id": str(run.id),
        "references": run.inputs,
    }


def facts_of_runs(runs: Sequence[Run]) -> dict[str, Any]:
    """``runs`` were started together, so the same AI answers all of them."""
    first = runs[0]

    if len(runs) == 1:
        return run_facts(first)

    return {
        "capability": first.feature,
        "model": first.model_name,
        "sample": first.sample,
        "run_ids": [str(run.id) for run in runs],
    }


# --- Finding the entry that is undone -----------------------------------------------------------

# One request gives a few suggestions about each model, so this is more than there ever are.
_ENTRIES_OF_A_REQUEST = 100


def entry_of_acceptance(
    session: Session, *, model_id: UUID, correlation_id: str, proposal_id: UUID
) -> ActivityEntry | None:
    """None when the tag was accepted in the library itself, which wrote its own entry."""
    wanted = ActivityFilter(
        item_ids=(model_id,),
        actions=("ai.proposal_accepted",),
        correlation_ids=(UUID(correlation_id),),
    )
    entries, _ = activity.list_events(session, wanted, limit=_ENTRIES_OF_A_REQUEST)

    return next(
        (entry for entry in entries if entry.facts.get("proposal_id") == str(proposal_id)), None
    )
