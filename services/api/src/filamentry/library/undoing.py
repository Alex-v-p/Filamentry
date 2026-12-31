"""Undoing an entry of the library, and putting it back (D9, "Undo").

Also what the library tells the history about its entries: ``register``.
"""

from collections.abc import Callable, Collection, Mapping, Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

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
from filamentry.core.undo import FindItems, UndoRegistry, Waiting
from filamentry.library import history_text
from filamentry.library.indexing import VISIBLE_TAG_STATES, reindex, reindex_tags
from filamentry.library.models import Collection as ModelCollection
from filamentry.library.models import Model, Part, Revision, Tag, TagName
from filamentry.library.naming import keep_tag_name
from filamentry.library.part_edits import announce_part_edits
from filamentry.library.records import lock_models
from filamentry.library.tag_suggestions import (
    SuggestionOutcome,
    decided_suggestions,
    open_suggestions,
)
from filamentry.library.undo_rows import (
    RowChange,
    is_as_left,
    keep,
    kept,
    lock_named,
    model_ids_of,
    models_to_archive,
    put_back,
)
from filamentry.library.units import announce_units

# These say nothing that a search looks for, so the index stays as it is.
_NOT_SEARCHED = {"member", "collection", "tag_name", "saved_search"}
_ABOUT_TAGS = {"tag", "tag_proposal"}

# The fact of an undo that says what kind of entry it all started with.
_FIRST_ACTION = "first_action"


# Raises when one of these models, which are locked, may not be archived now.
type ArchiveCheck = Callable[[Sequence[UUID]], None]


def undo(
    session: Session,
    actor: Actor,
    event_id: UUID,
    *,
    check_archiving: ArchiveCheck | None = None,
) -> UUID:
    """Puts back exactly what the entry changed, and returns the entry about that.

    Undoing that one puts it back again. Refused when a value was changed since, also when no
    entry says so. A model that was deleted for good meanwhile is left out: the others still get
    back what they had.

    Undoing "Put back" archives models again. Whether they may be archived depends on plans and
    prints, which the library doesn't know: without ``check_archiving`` such an undo is refused.
    """
    # The rows of a deleted model went with it.
    changes = kept(session, event_id)
    models = lock_models(session, model_ids_of(changes))
    lock_named(session, changes)
    entry = activity.require_undoable(session, event_id)

    if not changes:
        raise _refusal(NOT_OFFERED)

    if not all(is_as_left(session, one) for one in changes):
        raise _refusal(CHANGED_SINCE)

    to_archive = models_to_archive(changes)

    if to_archive:
        if check_archiving is None:
            raise ConflictError(
                "Undoing this would archive a model. Archive it in the library instead.",
                code="archiving_not_checked",
            )

        check_archiving(to_archive)

    try:
        with session.begin_nested():
            put_back(session, changes)
            _keep_tags_in_list(session, changes)
    except (IntegrityError, StaleDataError) as error:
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
    taken_back = [one.reversed for one in changes]
    keep(session, undone_id, taken_back)
    announce_part_edits(session, undone_id, taken_back, undoes_id=event_id)
    _follow(session, changes, models)
    announce_units(session, actor, _with_another_unit(changes))

    return undone_id


def _with_another_unit(changes: Sequence[RowChange]) -> list[UUID]:
    return [
        UUID(one.row.key[0])
        for one in changes
        if one.row.table == "revision" and one.after and "unit_choice" in one.after
    ]


def undo_several(
    session: Session,
    actor: Actor,
    event_ids: Sequence[UUID],
    *,
    check_archiving: ArchiveCheck | None = None,
) -> list[UUID]:
    """Undoes one action that was made in several tries, such as "Try again" after a change of
    several models. Each entry gets its own undo, so each reads "Undone".

    All or nothing: a refusal of one is raised, and the caller's transaction then keeps nothing.
    Returns the entries about the undoing; giving those here again puts everything back.
    """
    # IDs are in the order of time, and the newest is taken back first.
    newest_first = sorted(set(event_ids), reverse=True)

    # Everything is locked up front, so two requests never wait for each other in a circle.
    changes = [change for event_id in newest_first for change in kept(session, event_id)]
    lock_models(session, model_ids_of(changes))
    lock_named(session, changes)

    return [
        undo(session, actor, event_id, check_archiving=check_archiving) for event_id in newest_first
    ]


def _keep_tags_in_list(session: Session, changes: Sequence[RowChange]) -> None:
    """Every tag on a model is in the owner's list of tags, also after an undo.

    An undo that takes a name out of the list is refused while a model still uses it. One that
    gives a model its tag back also gives the list its name back, when that was deleted since.
    """
    names_taken = [
        one.after["key"]
        for one in changes
        if one.row.table == "tag_name" and one.after and "key" in one.after
    ]
    still_used = session.scalar(
        select(Tag.id)
        .where(
            Tag.key.in_(names_taken),
            Tag.state.in_(VISIBLE_TAG_STATES),
            ~select(TagName.id).where(TagName.key == Tag.key).exists(),
        )
        .limit(1)
    )

    if still_used is not None:
        raise _refusal(CHANGED_SINCE)

    tag_ids = [UUID(one.row.key[0]) for one in changes if one.row.table == "tag"]
    labels = session.scalars(
        select(Tag.label)
        .where(Tag.id.in_(tag_ids), Tag.state.in_(VISIBLE_TAG_STATES))
        .distinct()
        .order_by(Tag.label)
    ).all()

    for label in labels:
        keep_tag_name(session, label)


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


# --- What the history asks the library ------------------------------------------------------------


def register(registry: UndoRegistry) -> None:
    """What an entry says about the library that can change later.

    Undoing the entries themselves is registered by ``catalogue``, which can do the whole undo.
    """
    registry.add_still_waiting(("tag.suggested",), _suggested_tags_now)

    registry.add_items("model", _find_models)
    registry.add_items("part", _find_parts)
    registry.add_items("revision", _find_revisions)
    registry.add_items("collection", _finder(ModelCollection), can_come_back=True)
    registry.add_items("tag", _finder(TagName), can_come_back=True)


_NOW: Mapping[SuggestionOutcome, Waiting] = {
    SuggestionOutcome.ACCEPTED: Waiting.ACCEPTED,
    SuggestionOutcome.ALREADY_THERE: Waiting.ACCEPTED,
    SuggestionOutcome.REJECTED: Waiting.REJECTED,
    # The owner typed the tag himself, so nobody has to answer the suggestion any more.
    SuggestionOutcome.OVERTAKEN: Waiting.OVER,
}


def _suggested_tags_now(session: Session, entries: Sequence[ActivityEntry]) -> dict[UUID, Waiting]:
    suggestions = {entry.id: _suggestion_of(entry) for entry in entries}
    decided = decided_suggestions(session, [one for one in suggestions.values() if one])
    still_open = set(open_suggestions(session))
    now = {}

    for entry_id, suggestion_id in suggestions.items():
        if suggestion_id in still_open:
            now[entry_id] = Waiting.OPEN
        elif suggestion_id in decided:
            now[entry_id] = _NOW[decided[suggestion_id].outcome]
        else:
            now[entry_id] = Waiting.OVER

    return now


def _suggestion_of(entry: ActivityEntry) -> UUID | None:
    """The entry has one fact: the tag as it was suggested. Without it nobody can answer."""
    if not entry.facts:
        return None

    [values] = entry.facts.values()
    suggestion_id = values["to"]["proposal_id"]

    return UUID(suggestion_id) if suggestion_id else None


def _find_models(session: Session, ids: Collection[UUID]) -> dict[UUID, bool]:
    query = select(Model.id, Model.is_demo).where(Model.id.in_(ids))

    return {row.id: row.is_demo for row in session.execute(query)}


def _find_parts(session: Session, ids: Collection[UUID]) -> dict[UUID, bool]:
    query = select(Part.id, Model.is_demo).join(Model).where(Part.id.in_(ids))

    return {row.id: row.is_demo for row in session.execute(query)}


def _find_revisions(session: Session, ids: Collection[UUID]) -> dict[UUID, bool]:
    query = (
        select(Revision.id, Model.is_demo)
        .join(Part, Part.id == Revision.part_id)
        .join(Model, Model.id == Part.model_id)
        .where(Revision.id.in_(ids))
    )

    return {row.id: row.is_demo for row in session.execute(query)}


def _finder(table: type[ModelCollection | TagName]) -> FindItems:
    """Collections and tags don't keep whether they came with the demo data."""

    def find(session: Session, ids: Collection[UUID]) -> dict[UUID, bool | None]:
        return dict.fromkeys(session.scalars(select(table.id).where(table.id.in_(ids))), None)

    return find
