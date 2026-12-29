"""Small helpers shared by the library's own files: looking records up and writing history."""

from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    NO_UNDO,
    ActivityEvent,
    ActivityOutcome,
    Actor,
    ActorType,
    LinkedItem,
    LinkPart,
    Sentence,
    SentencePart,
    TextPart,
    UndoRule,
    Wording,
)
from filamentry.activity.sentences import SENTENCE_LIMIT, write
from filamentry.core.clock import utc_now
from filamentry.core.errors import ChangedElsewhereError, ConflictError, NotFoundError
from filamentry.library.history_text import Words
from filamentry.library.models import (
    Collection,
    Model,
    ModelFile,
    Part,
    Revision,
    TagName,
)
from filamentry.library.part_edits import announce_part_edits
from filamentry.library.undo_rows import Rows, changes_since, keep

# --- Writing history ----------------------------------------------------------------------------

# The moment on the recording's clock while demo data is loaded, else nothing.
_demo_moment: ContextVar[datetime | None] = ContextVar("library_demo_moment", default=None)

SAMPLE_ENTRY = UndoRule(possible=False, reason="sample_entry")

_WHO = {
    ActorType.OWNER: "You",
    ActorType.AI: "AI",
    ActorType.APP: "Filamentry",
    ActorType.CONNECTOR: "The printer",
}

# "Added a note to Cable comb" reads "You added a note" in the history of Cable comb.
_LEFT_OUT_WITH_THE_NAME = (" of ", " to ", " from ", " for ", " in ")


@contextmanager
def recorded_as_demo(moment: datetime) -> Iterator[None]:
    """Everything the library records in this block came with the demo data, at that moment."""
    token = _demo_moment.set(moment)

    try:
        yield
    finally:
        _demo_moment.reset(token)


def is_demo_being_loaded() -> bool:
    return _demo_moment.get() is not None


def moment_of_change() -> datetime:
    """Now, or the moment on the recording's clock for what comes with the demo data."""
    return _demo_moment.get() or utc_now()


def log(
    session: Session,
    actor: Actor,
    action: str,
    target: LinkedItem | None,
    sentence: Wording,
    detail: Wording | None,
    *,
    in_model: Mapping[UUID, Words] | None = None,
    models: Sequence[LinkedItem],
    before: Rows | None = None,
    items: Sequence[LinkedItem] = (),
    changes: dict[str, Any] | None = None,
    facts: dict[str, Any] | None = None,
    changed_values: Sequence[str] = (),
    can_undo: bool = True,
    undo_also_needs: Sequence[str] = (),
    ends_undo: Mapping[str, str] | None = None,
    outcome: ActivityOutcome = ActivityOutcome.SUCCEEDED,
    ai: dict[str, Any] | None = None,
    sample: bool = False,
) -> UUID:
    """Writes one entry, found from every model in ``models`` and from the other ``items``.
    Returns its ID, which Undo takes.

    The text comes from ``history_text.py``; ``in_model`` is only there for ``Words`` that have it.
    ``target`` is None for a change of several models. ``changed_values`` are names from
    ``undo_values.py``: the entry can be undone while they stay as it left them, and it ends the
    undo of older entries about them. ``undo_also_needs`` are values it did not change itself;
    ``ends_undo`` adds values with a reason of their own.

    ``before`` are the rows as they were, from ``undo_rows.rows_of``. An entry that can be undone
    needs them, so call this when all changes are made.
    """
    demo_moment = _demo_moment.get()
    is_sample = sample or demo_moment is not None
    undo = NO_UNDO

    if can_undo and is_sample:
        undo = SAMPLE_ENTRY
    elif can_undo:
        undo = UndoRule(possible=True, depends_on=(*changed_values, *undo_also_needs))

    same_words = Words(sentence=sentence, detail=detail)
    own_models = [
        with_own_words(actor, model, (in_model or {}).get(model.id, same_words)) for model in models
    ]
    event_id = activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type=target.kind if target else "library",
            target_id=target.id if target else None,
            target_label=target.name if target else None,
            sentence=sentence,
            detail=detail,
            items=(*own_models, *items),
            changes=changes or {},
            facts=facts or {},
            undo=undo,
            ends_undo={**dict.fromkeys(changed_values, CHANGED_SINCE), **(ends_undo or {})},
            outcome=outcome,
            ai=ai,
            occurred_at=demo_moment,
            sample=is_sample,
        ),
    )

    if undo.possible:
        if before is None:
            raise ValueError(f"{action} can be undone, so it needs the rows as they were.")

        changed_rows = list(changes_since(session, before))
        keep(session, event_id, changed_rows)
        announce_part_edits(session, event_id, changed_rows)

    return event_id


def with_own_words(actor: Actor, model: LinkedItem, words: Words) -> LinkedItem:
    """The model with the sentence for its own history: "You added it"."""
    sentence = _in_own_history(actor, model.id, words.sentence)

    return replace(model, sentence=sentence, detail=words.detail)


def _in_own_history(actor: Actor, model_id: UUID, sentence: Wording) -> Sentence:
    """The sentence for the history of the model itself: "You archived it", "You added a note"."""
    first, *others = write(sentence, SENTENCE_LIMIT).parts
    assert isinstance(first, TextPart)  # noqa: S101 - every sentence starts with its verb
    parts: list[SentencePart] = [
        TextPart(f"{_WHO[actor.type]} {first.text[:1].lower()}{first.text[1:]}")
    ]

    for part in others:
        if not (isinstance(part, LinkPart) and part.id == model_id):
            parts.append(part)
            continue

        before = parts[-1]
        word = _word_before_name(before)

        if isinstance(before, TextPart) and word:
            parts[-1] = TextPart(before.text.removesuffix(word))
        else:
            parts.append(TextPart("it"))

    return Sentence(tuple(parts))


def _word_before_name(part: SentencePart) -> str | None:
    if not isinstance(part, TextPart):
        return None

    return next((word for word in _LEFT_OUT_WITH_THE_NAME if part.text.endswith(word)), None)


# --- What an entry links to ---------------------------------------------------------------------


def model_item(model: Model) -> LinkedItem:
    return LinkedItem("model", model.id, model.name)


def part_item(model: Model, part: Part) -> LinkedItem:
    # The only part of a simple model goes by the name of the model.
    return LinkedItem("part", part.id, part.name or model.name)


def named_part(model: Model, part: Part) -> LinkedItem | None:
    """The part as a sentence may mention it: not at all in a simple model."""
    return part_item(model, part) if part.name else None


def revision_item(model: Model, part: Part, revision: Revision) -> LinkedItem:
    owner = f"{part.name} in {model.name}" if part.name else model.name

    return LinkedItem("revision", revision.id, f"{owner}, revision {revision.label}")


def tag_item(tag: TagName) -> LinkedItem:
    return LinkedItem("tag", tag.id, tag.label)


def collection_item(collection: Collection) -> LinkedItem:
    return LinkedItem("collection", collection.id, collection.name)


def file_item(reference: ModelFile) -> LinkedItem:
    return LinkedItem("file", reference.id, reference.display_name)


# --- Looking up ---------------------------------------------------------------------------------


def get_model(session: Session, model_id: UUID, *, lock: bool = False) -> Model:
    if lock:
        # Unsaved changes first: the locked read replaces what the session holds.
        session.flush()

    model = session.get(Model, model_id, with_for_update=lock, populate_existing=lock)

    if model is None:
        raise NotFoundError("This model does not exist.")

    return model


def model_names(session: Session, model_ids: Collection[UUID]) -> dict[UUID, str]:
    """Names of the requested models, including archived ones."""
    if not model_ids:
        return {}

    return {
        model_id: name
        for model_id, name in session.execute(
            select(Model.id, Model.name).where(Model.id.in_(model_ids))
        )
    }


def lock_models(session: Session, model_ids: Iterable[UUID]) -> dict[UUID, Model]:
    """Locks these models in ID order, so that two changes of several can't wait for each other.

    IDs that don't exist are left out.
    """
    session.flush()
    models = session.scalars(
        select(Model)
        .where(Model.id.in_(list(model_ids)))
        .order_by(Model.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    return {model.id: model for model in models}


def check_all_locked(models: Mapping[UUID, Model], wanted: Iterable[UUID]) -> None:
    """Refuses when a model joined a tag or collection after ``models`` were locked.

    Models are locked before the tag or collection itself, so call this with the models it has
    once that one is locked too. Locking the new one now could deadlock; a second try works.
    """
    if any(model_id not in models for model_id in wanted):
        raise ChangedElsewhereError()


def get_part(session: Session, part_id: UUID) -> Part:
    part = session.get(Part, part_id)

    if part is None:
        raise NotFoundError("This part does not exist.")

    return part


def get_revision(session: Session, revision_id: UUID) -> Revision:
    revision = session.get(Revision, revision_id)

    if revision is None:
        raise NotFoundError("This revision does not exist.")

    return revision


def lock_part(session: Session, part_id: UUID) -> tuple[Model, Part]:
    """Locks the part's model and reads the part again, as the lock holder before us left it."""
    model = get_model(session, get_part(session, part_id).model_id, lock=True)
    part = get_part(session, part_id)
    session.refresh(part)

    return model, part


def lock_revision(session: Session, revision_id: UUID) -> tuple[Model, Part, Revision]:
    """Like ``lock_part``; a merge or split may have moved the revision while we waited."""
    revision = get_revision(session, revision_id)
    model = get_model(session, get_part(session, revision.part_id).model_id, lock=True)
    session.refresh(revision)
    part = get_part(session, revision.part_id)
    session.refresh(part)

    return model, part, revision


def check_is_there(part: Part, revision: Revision) -> None:
    """For an answer about a revision that its page may still show on another device."""
    if part.archived_at is not None:
        raise ConflictError("Bring this part back first.", code="part_archived")

    if revision.archived_at is not None:
        raise ConflictError("Bring this revision back first.", code="revision_archived")


def get_model_file(session: Session, model_file_id: UUID) -> ModelFile:
    reference = session.get(ModelFile, model_file_id)

    if reference is None:
        raise NotFoundError("This file is not in the library.")

    return reference


def active_parts(session: Session, model_id: UUID) -> list[Part]:
    """The parts in use, in the owner's order."""
    return list(
        session.scalars(
            select(Part)
            .where(Part.model_id == model_id, Part.archived_at.is_(None))
            .order_by(Part.position, Part.id)
        )
    )


def revision_owner(session: Session, revision: Revision) -> tuple[Model, Part]:
    part = get_part(session, revision.part_id)

    return get_model(session, part.model_id), part
