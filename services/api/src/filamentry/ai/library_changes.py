"""Changes to the library that AI proposes, and what the owner decides about them (D8).

A proposal never changes the library: ``accept`` does, with the ticked models, through the same
functions as doing it by hand and in one transaction with the state. How a proposal ends:

- The owner closes its last open panel, or 24 real hours pass. Nothing else ends it.
- While a save is worked on nothing ends it and nothing turns it down. The save marks the proposal
  with its key in a transaction of its own first; whoever comes later sees by the lock on that key
  whether somebody still works on it. A save that was refused or never came leaves it open.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    NOT_OFFERED,
    OWNER,
    Actor,
    LinkedItem,
)
from filamentry.activity.sentences import counted
from filamentry.ai import change_history
from filamentry.ai.contracts import ChangeSort, ChangeState
from filamentry.ai.models import ChangePanel, LibraryChange, Run
from filamentry.ai.named_places import has_only_known_numbers
from filamentry.ai.schemas_ask import (
    AcceptChangeRequest,
    AnswerLink,
    ChangeItem,
    LibraryChangeOut,
    UndoneChange,
)
from filamentry.ai.tools import Arguments
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.core.idempotency import known_outcome, try_to_hold_key
from filamentry.core.undo import UndoEffect, UndoHandler, UndoRegistry
from filamentry.library import service as library
from filamentry.library.contracts import CollectionInfo, LibraryQuery, ResultLayout
from filamentry.library.schemas_browse import ModelSummary

OPEN_FOR = timedelta(hours=24)
# As many as one request can name.
_MOST_MODELS = 1000


# ── Proposing ───────────────────────────────────────────────────────────────────────────────────
def propose(session: Session, run: Run, args: Arguments, question: str) -> LibraryChange | None:
    """None: nothing in the library fits what was asked, so there is nothing to propose."""
    sort = args.change

    if sort is None:
        return None

    collection = None
    name = args.name
    words = args.models_text or args.model_text or args.text

    if sort is ChangeSort.COLLECTION_MODELS:
        collection = _collection_named(session, args.collection or name)
        name = None

        if collection is None:
            return None

    models = _models_with(session, words, only_sample=run.sample)

    if sort is ChangeSort.NEW_COLLECTION:
        # A name is the owner's to type. A number in it that nobody gave is left out with the rest.
        if name is None or not has_only_known_numbers(name, [question, *(m.name for m in models)]):
            name = words

        name = None if name is None else " ".join(name.split())
    elif sort is ChangeSort.TAG_MODELS and name is None:
        return None

    change = LibraryChange(
        run_id=run.id,
        sort=sort,
        collection_id=None if collection is None else collection.id,
        name=name,
        items=[],
        state=ChangeState.OPEN,
        sample=run.sample,
        ends_at=utc_now() + OPEN_FOR,
    )
    is_removed = sort is ChangeSort.COLLECTION_MODELS and args.is_taken_out
    affected = [one for one in models if _changes_something(change, one, is_removed=is_removed)]

    if not affected:
        return None

    change.items = [
        {"model_id": str(one.id), "name": one.name, "is_removed": is_removed} for one in affected
    ]
    session.add(change)
    session.flush()

    return change


def _models_with(session: Session, words: str | None, *, only_sample: bool) -> list[ModelSummary]:
    if words is None:
        return []

    found = library.ranked_models(session, LibraryQuery(text=words))

    # A model with only some of the words isn't what was asked for.
    if found.search is None or found.search.layout is ResultLayout.SOME_WORDS:
        return []

    # After one clear match come related models, which nobody named.
    is_one = found.search.layout is ResultLayout.ONE
    models = library.model_summaries(session, found.model_ids[: 1 if is_one else _MOST_MODELS])

    return [one for one in models if one.is_demo or not only_sample]


def _changes_something(change: LibraryChange, model: ModelSummary, *, is_removed: bool) -> bool:
    """An archived model takes part in no change, as by hand."""
    if model.archived_at is not None:
        return False

    match ChangeSort(change.sort):
        case ChangeSort.NEW_COLLECTION:
            return True
        case ChangeSort.COLLECTION_MODELS:
            return is_removed == any(one.id == change.collection_id for one in model.collections)
        case ChangeSort.TAG_MODELS:
            return not _has_tag(model, change.name)


def _has_tag(model: ModelSummary, tag: str | None) -> bool:
    return tag is not None and any(library.is_same_tag(own, tag) for own in model.tags)


def _plain(name: str) -> str:
    return " ".join(name.split()).casefold()


def _collection_named(session: Session, name: str | None) -> CollectionInfo | None:
    if name is None:
        return None

    return next(
        (one for one in library.list_collections(session) if _plain(one.name) == _plain(name)),
        None,
    )


def _collection(session: Session, collection_id: UUID | None) -> CollectionInfo | None:
    return next((one for one in library.list_collections(session) if one.id == collection_id), None)


# ── Reading ─────────────────────────────────────────────────────────────────────────────────────
def get(session: Session, change_id: UUID, *, lock: bool = False) -> LibraryChange:
    change = session.get(
        LibraryChange, change_id, with_for_update=lock or None, populate_existing=lock
    )

    if change is None:
        raise NotFoundError("This proposal does not exist.")

    return change


def of_run(session: Session, run_id: UUID) -> LibraryChange | None:
    return session.scalars(
        select(LibraryChange).where(LibraryChange.run_id == run_id)
    ).one_or_none()


def view(session: Session, change: LibraryChange) -> LibraryChangeOut:
    state, decided_at = _state_now(session, change)
    is_undecided = state in (ChangeState.OPEN, ChangeState.SAVING)
    collection = _collection(session, change.collection_id)
    same_name = None

    if is_undecided and change.sort == ChangeSort.NEW_COLLECTION:
        same_name = _collection_named(session, change.name)

    models = _models_of(session, change)
    present = {one.id for one in _present(change, models)}

    return LibraryChangeOut(
        id=change.id,
        run_id=change.run_id,
        sort=ChangeSort(change.sort),
        state=state,
        collection=None if collection is None else _link(collection),
        name=change.name,
        same_name=None if same_name is None else _link(same_name),
        # Before a decision the list is the present one; after it, what was decided about.
        items=[
            ChangeItem(
                model_id=item["model_id"],
                name=item["name"],
                is_demo=(model := models.get(UUID(item["model_id"]))) is not None and model.is_demo,
                is_removed=item["is_removed"],
            )
            for item in change.items
            if not is_undecided or UUID(item["model_id"]) in present
        ],
        sample=change.sample,
        made_at=change.created_at,
        ends_at=change.ends_at,
        decided_at=decided_at,
    )


def _link(collection: CollectionInfo) -> AnswerLink:
    return AnswerLink(
        kind="collection", id=collection.id, name=collection.name, code=None, is_demo=False
    )


def _models_of(session: Session, change: LibraryChange) -> dict[UUID, ModelSummary]:
    ids = [UUID(item["model_id"]) for item in change.items]

    return {one.id: one for one in library.model_summaries(session, ids)}


def _present(change: LibraryChange, models: dict[UUID, ModelSummary]) -> list[ModelSummary]:
    """The models of the list that the change would still do something to."""
    return [
        model
        for item in change.items
        if (model := models.get(UUID(item["model_id"]))) is not None
        and _changes_something(change, model, is_removed=item["is_removed"])
    ]


def _state_now(session: Session, change: LibraryChange) -> tuple[ChangeState, datetime | None]:
    """A save that nobody works on any more left the proposal open. One that is over 24 h old and
    still open has ended, also before the clean-up came by."""
    state = ChangeState(change.state)

    if state is ChangeState.SAVING and not _is_worked_on(session, change):
        state = ChangeState.OPEN

    if state is ChangeState.OPEN and utc_now() >= change.ends_at:
        return ChangeState.ENDED, change.ends_at

    return state, change.decided_at


def _is_worked_on(session: Session, change: LibraryChange) -> bool:
    if change.save_key is None:
        return False

    # Held by its request until that is over, whatever its outcome is.
    if not try_to_hold_key(session, change.save_key):
        return True

    outcome = known_outcome(session, change.save_key)

    return outcome is not None and outcome.result is not None


# ── Deciding ────────────────────────────────────────────────────────────────────────────────────
def accept(
    session: Session, actor: Actor, change_id: UUID, wanted: AcceptChangeRequest, key: str
) -> None:
    """``key`` is that of the request, which holds it. Accepted already: nothing happens twice."""
    _mark_as_saving(change_id, key)
    change = get(session, change_id, lock=True)

    if change.state in (ChangeState.ACCEPTED, ChangeState.UNDONE):
        return

    if change.state != ChangeState.SAVING or change.save_key != key:
        raise _refusal(session, change)

    _apply(session, actor, change, wanted)


def _mark_as_saving(change_id: UUID, key: str) -> None:
    """In a transaction of its own, so that an "Ended" that comes in now sees it."""
    with unit_of_work() as session:
        change = session.get(LibraryChange, change_id, with_for_update=True)

        if change is None:
            return

        # A repeat of a save that got no answer. Nobody else works on this key: the caller has it.
        if change.state == ChangeState.SAVING and change.save_key == key:
            state = ChangeState.ENDED if utc_now() >= change.ends_at else ChangeState.OPEN
        else:
            state, _ = _state_now(session, change)

        if state is ChangeState.OPEN:
            change.state = ChangeState.SAVING
            change.save_key = key
            change.version += 1
        elif state is ChangeState.ENDED:
            _end(change, change.decided_at or change.ends_at)


def _refusal(session: Session, change: LibraryChange) -> ConflictError:
    state, _ = _state_now(session, change)

    match state:
        case ChangeState.SAVING | ChangeState.OPEN:
            return ConflictError(
                "This proposal is being saved. Wait for its answer.", code="change_being_saved"
            )
        case ChangeState.TURNED_DOWN:
            return ConflictError(
                "This proposal was already turned down.", code="change_turned_down"
            )
        case ChangeState.ENDED:
            return ConflictError("This proposal has ended. Ask again.", code="change_ended")
        case _:
            return ConflictError("This proposal was already accepted.", code="change_accepted")


def _end(change: LibraryChange, at: datetime) -> None:
    change.state = ChangeState.ENDED
    change.decided_at = at
    change.save_key = None
    change.version += 1


def _apply(
    session: Session, actor: Actor, change: LibraryChange, wanted: AcceptChangeRequest
) -> None:
    chosen = list(dict.fromkeys(wanted.model_ids))
    models = _models_of(session, change)
    present = {one.id for one in _present(change, models)}

    if not present.issuperset(chosen):
        raise _list_changed(change, chosen, present)

    is_removed = any(item["is_removed"] for item in change.items)
    event_ids: list[UUID] = []
    made_collection = False

    if change.sort == ChangeSort.TAG_MODELS:
        if change.name is None:
            raise ConflictError("This proposal has ended. Ask again.", code="change_ended")

        result = library.bulk_tags(session, actor, chosen, add=[change.name], remove=[])
    else:
        collection_id = change.collection_id or wanted.collection_id

        if collection_id is None:
            name = wanted.name or change.name

            if not name or not name.strip():
                raise InvalidInputError("Type a name.")

            made = library.create_collection(session, actor, name)
            collection_id, made_collection = made.id, True
            event_ids += [made.event_id] if made.event_id is not None else []

        result = library.bulk_collections(
            session,
            actor,
            chosen,
            add=[] if is_removed else [collection_id],
            remove=[collection_id] if is_removed else [],
        )
        change.collection_id = collection_id

    refused = {item.model_id for item in result.items if item.refusal is not None}

    if refused:
        raise _list_changed(change, chosen, set(chosen) - refused)

    event_ids += [result.event_id] if result.event_id is not None else []
    collection = _collection(session, change.collection_id)

    if collection is not None:
        change.name = collection.name

    change.items = [item for item in change.items if UUID(item["model_id"]) in chosen]
    change.state = ChangeState.ACCEPTED
    change.decided_at = utc_now()
    change.version += 1
    title = change_history.title_of(
        change,
        collection_name=None if collection is None else collection.name,
        count=len(change.items),
    )
    event_id = change_history.accepted(
        session, actor, change, title=title, collection=_item(collection)
    )
    change.outcome = {
        "event_id": str(event_id),
        "library_event_ids": [str(one) for one in event_ids],
        "made_collection": made_collection,
        "collection_name": None if collection is None else collection.name,
        "model_ids": [str(item.model_id) for item in result.items if item.changed],
    }
    session.flush()


def _item(collection: CollectionInfo | None) -> LinkedItem | None:
    return None if collection is None else LinkedItem("collection", collection.id, collection.name)


def _list_changed(
    change: LibraryChange, chosen: Sequence[UUID], present: Collection[UUID]
) -> ConflictError:
    names = {UUID(item["model_id"]): item["name"] for item in change.items}
    gone = [{"model_id": str(one), "name": names.get(one)} for one in chosen if one not in present]

    return ConflictError(
        "Something changed meanwhile. Look at the list again.",
        code="change_list_changed",
        context={"gone": gone},
    )


def turn_down(session: Session, actor: Actor, change_id: UUID) -> None:
    change = get(session, change_id, lock=True)
    state, _ = _state_now(session, change)

    if state is ChangeState.TURNED_DOWN:
        return

    if state is not ChangeState.OPEN:
        raise _refusal(session, change)

    change.state = ChangeState.TURNED_DOWN
    change.decided_at = utc_now()
    change.save_key = None
    change.version += 1
    collection = _collection(session, change.collection_id)
    title = change_history.title_of(
        change,
        collection_name=change.name if collection is None else collection.name,
        count=len(change.items),
    )
    change_history.turned_down(session, actor, change, title=title, collection=_item(collection))
    session.flush()


# ── Panels ──────────────────────────────────────────────────────────────────────────────────────
def open_panel(session: Session, change_id: UUID, panel_id: UUID) -> None:
    change = get(session, change_id, lock=True)
    state, _ = _state_now(session, change)

    if state not in (ChangeState.OPEN, ChangeState.SAVING):
        return

    session.execute(
        insert(ChangePanel)
        .values(change_id=change_id, panel_id=panel_id, opened_at=utc_now())
        .on_conflict_do_nothing()
    )


def close_panel(session: Session, change_id: UUID, panel_id: UUID) -> None:
    """Refused while a save is worked on: the panel then counts as open, so that save can win and
    a save that fails finds the proposal as it was."""
    change = get(session, change_id, lock=True)
    state, _ = _state_now(session, change)

    if state is ChangeState.SAVING:
        raise _refusal(session, change)

    session.execute(
        delete(ChangePanel).where(
            ChangePanel.change_id == change_id, ChangePanel.panel_id == panel_id
        )
    )
    others = session.scalar(
        select(func.count()).select_from(ChangePanel).where(ChangePanel.change_id == change_id)
    )

    if state is ChangeState.OPEN and not others:
        _end(change, utc_now())
        session.flush()


def end_old_changes(factory: sessionmaker[Session]) -> None:
    """24 hours after a proposal was made, unless its save is worked on."""
    with unit_of_work(factory) as session:
        old = session.scalars(
            select(LibraryChange)
            .where(
                LibraryChange.state.in_([ChangeState.OPEN, ChangeState.SAVING]),
                LibraryChange.ends_at <= utc_now(),
            )
            .with_for_update(skip_locked=True)
        ).all()

        for change in old:
            state, ended_at = _state_now(session, change)

            if state is ChangeState.ENDED:
                _end(change, ended_at or change.ends_at)


# ── Undo ────────────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class TakenBack:
    event_id: UUID | None
    detail: str | None


def undo(session: Session, actor: Actor, change_id: UUID) -> None:
    if get(session, change_id, lock=True).state != ChangeState.UNDONE:
        take_back(session, actor, change_id)


def undone_view(session: Session, change_id: UUID) -> UndoneChange:
    change = get(session, change_id)
    kept = _collection(session, change.collection_id)
    made_collection = (change.outcome or {}).get("made_collection", False)

    return UndoneChange(
        change=view(session, change),
        kept=[_link(kept)] if made_collection and kept is not None else [],
    )


def take_back(session: Session, actor: Actor, change_id: UUID) -> TakenBack:
    """Only what the proposal added and nobody changed since. As a whole when nothing changed."""
    change = get(session, change_id, lock=True)

    if change.state != ChangeState.ACCEPTED or change.outcome is None:
        raise ConflictError("Only an accepted proposal can be undone.", code="change_not_accepted")

    outcome = change.outcome
    event_ids = [UUID(one) for one in outcome["library_event_ids"]]
    detail = None

    if not _undone_as_a_whole(session, actor, event_ids):
        detail = _take_back_the_rest(session, actor, change)

    change.state = ChangeState.UNDONE
    change.decided_at = utc_now()
    change.version += 1
    event_id = change_history.undone(session, actor, change, UUID(outcome["event_id"]), detail)
    session.flush()

    return TakenBack(event_id, detail)


def _undone_as_a_whole(session: Session, actor: Actor, event_ids: Sequence[UUID]) -> bool:
    if not event_ids:
        return False

    try:
        with session.begin_nested():
            library.undo_several(session, actor, event_ids)
    except ConflictError:
        return False

    return True


def _take_back_the_rest(session: Session, actor: Actor, change: LibraryChange) -> str:
    """What is still as the proposal left it. Returns what that was, for the history."""
    changed = {UUID(one) for one in (change.outcome or {})["model_ids"]}
    models = [one for one in _models_of(session, change).values() if one.id in changed]
    is_removed = any(item["is_removed"] for item in change.items)

    if change.sort == ChangeSort.TAG_MODELS:
        tagged = [one.id for one in models if _has_tag(one, change.name)]

        if not tagged or change.name is None:
            raise _nothing_left()

        library.bulk_tags(session, actor, tagged, add=[], remove=[change.name])

        return f'"{change.name}" removed from {counted(len(tagged), "model")}.'

    collection = _collection(session, change.collection_id)

    if collection is None:
        raise _nothing_left()

    # Those that are still where the proposal put them.
    left = [
        one.id
        for one in models
        if is_removed != any(place.id == collection.id for place in one.collections)
        and one.archived_at is None
    ]

    if left:
        library.bulk_collections(
            session,
            actor,
            left,
            add=[collection.id] if is_removed else [],
            remove=[] if is_removed else [collection.id],
        )

    is_deleted = _delete_if_unchanged(session, actor, change, collection)

    if not left and not is_deleted:
        raise _nothing_left()

    if is_deleted:
        return f'"{collection.name}" removed, the models stay.'

    moved = "put back in" if is_removed else "taken out of"

    return f'{counted(len(left), "model")} {moved} "{collection.name}", which stays.'


def _delete_if_unchanged(
    session: Session, actor: Actor, change: LibraryChange, collection: CollectionInfo
) -> bool:
    """A collection that the proposal made, that has the same name and no models any more."""
    outcome = change.outcome or {}

    if not outcome["made_collection"] or outcome["collection_name"] != collection.name:
        return False

    query = LibraryQuery(collection_ids=(collection.id,), include_archived=True)

    if library.ranked_models(session, query).model_ids:
        return False

    library.delete_collection(session, actor, collection.id)

    return True


def _nothing_left() -> ConflictError:
    return ConflictError(
        "You changed this since, so nothing was undone.",
        code="cannot_be_undone",
        context={"reason": CHANGED_SINCE, "by_event_id": None},
    )


# ── Undo from Activity ──────────────────────────────────────────────────────────────────────────
def register(registry: UndoRegistry) -> None:
    registry.add((change_history.ACCEPTED,), UndoHandler(preview=_preview_undo, undo=_undo_entry))


def _change_of_entry(session: Session, event_id: UUID) -> UUID:
    entry = activity.require_undoable(session, event_id)

    # The undo of an undo: a proposal is accepted once.
    if entry.action != change_history.ACCEPTED:
        raise ConflictError(
            "This can't be put back.",
            code="cannot_be_undone",
            context={"reason": NOT_OFFERED, "by_event_id": None},
        )

    return UUID(entry.facts["change_id"])


def _preview_undo(session: Session, event_id: UUID) -> UndoEffect:
    """Tries it out, and takes that back again."""
    change_id = _change_of_entry(session, event_id)
    trying = session.begin_nested()

    try:
        taken_back = take_back(session, OWNER, change_id)
    finally:
        trying.rollback()

    return UndoEffect(None, {}, facts={"detail": taken_back.detail})


def _undo_entry(session: Session, actor: Actor, event_id: UUID) -> UndoEffect:
    taken_back = take_back(session, actor, _change_of_entry(session, event_id))

    return UndoEffect(taken_back.event_id, {}, facts={"detail": taken_back.detail})
