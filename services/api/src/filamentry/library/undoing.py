"""Undoing an entry of the library, and putting it back (D9, "Undo")."""

from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    NOT_OFFERED,
    ActivityEntry,
    ActivityEvent,
    Actor,
    LinkedItem,
    Wording,
)
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.library import history_text
from filamentry.library.indexing import reindex, reindex_tags
from filamentry.library.models import Model
from filamentry.library.records import lock_models
from filamentry.library.undo_rows import RowChange, is_as_left, keep, kept, model_ids_of, put_back

# These say nothing that a search looks for, so the index stays as it is.
_NOT_SEARCHED = {"member", "collection", "tag_name", "saved_search"}
_ABOUT_TAGS = {"tag", "tag_proposal"}

# The fact of an undo that says what kind of entry it all started with.
_FIRST_ACTION = "first_action"


def undo(session: Session, actor: Actor, event_id: UUID) -> UUID:
    """Puts back exactly what the entry changed, and returns the entry about that.

    Undoing that one puts it back again. Refused when a value was changed since, also when no
    entry says so. A model that was deleted for good meanwhile is left out: the others still get
    back what they had.
    """
    # The rows of a deleted model went with it.
    changes = kept(session, event_id)
    models = lock_models(session, model_ids_of(changes))
    entry = activity.require_undoable(session, event_id)

    if not changes:
        raise _refusal(NOT_OFFERED)

    if not all(is_as_left(session, one) for one in changes):
        raise _refusal(CHANGED_SINCE)

    try:
        with session.begin_nested():
            put_back(session, changes)
    except IntegrityError as error:
        # Something new has the name, or refers to what would go.
        raise _refusal(CHANGED_SINCE) from error

    text = activity.undo_text(
        session,
        event_id,
        thing=_thing(entry),
        change=history_text.taken_back(entry.changes),
    )
    undone_id = activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="library.undone",
            target_type=entry.target_type,
            target_id=entry.target_id,
            target_label=entry.target_label,
            sentence=text.sentence,
            detail=text.detail,
            changes={
                field: change(values["to"], values["from"], values.get("unit"))
                for field, values in entry.changes.items()
                if values.keys() >= {"from", "to"}
            },
            facts={_FIRST_ACTION: entry.action, **entry.facts},
            undoes_event_id=event_id,
        ),
    )
    keep(session, undone_id, [one.reversed for one in changes])
    _follow(session, changes, models)

    return undone_id


def _refusal(reason: str) -> ConflictError:
    """The same answer as that of the history, which only knows about recorded changes."""
    return ConflictError(
        "This can't be undone any more.",
        code="cannot_be_undone",
        context={"reason": reason, "by_event_id": None},
    )


def _thing(entry: ActivityEntry) -> Wording | None:
    """``the tag "cable" on Cable comb``. None: the history repeats the sentence of the entry."""
    if entry.target_type != "model" or entry.target_id is None:
        return None

    facts = {name: value for name, value in entry.facts.items() if name != _FIRST_ACTION}

    match entry.facts.get(_FIRST_ACTION, entry.action), facts:
        case "tag.added" | "tag.removed", _ if len(facts) == 1:
            ((_, values),) = facts.items()
            label = (values["to"] or values["from"])["label"]
        case "models.tagged", {"added": [label], "removed": []}:
            pass
        case "models.tagged", {"added": [], "removed": [label]}:
            pass
        case _:
            return None

    model = LinkedItem("model", entry.target_id, entry.target_label)

    return t'the tag "{label}" on {model}'


def _follow(session: Session, changes: list[RowChange], models: dict[UUID, Model]) -> None:
    """What else depends on the values that came back."""
    now = utc_now()

    for one in changes:
        # An edit form that was open before this would otherwise undo it.
        if one.row.table in ("member", "alias") and one.model_id in models:
            models[one.model_id].updated_at = now

    searched = {
        one.model_id for one in changes if one.model_id and one.row.table not in _NOT_SEARCHED
    }

    if all(one.row.table in _ABOUT_TAGS for one in changes if one.model_id in searched):
        reindex_tags(session, searched)
        return

    for model_id in sorted(searched):
        reindex(session, model_id)
