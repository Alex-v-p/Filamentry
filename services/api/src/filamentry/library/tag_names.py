"""Tags themselves: listing, making, renaming, merging and deleting, for all models at once."""

from collections import defaultdict
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from filamentry.activity.contracts import CHANGED_SINCE, Actor
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.core.ids import new_id
from filamentry.library import history_names_text
from filamentry.library.contracts import (
    SavedChange,
    SuggestionOrigin,
    TagAddedBy,
    TagAppliedBy,
    TagInfo,
    TagOverview,
    TagState,
)
from filamentry.library.indexing import VISIBLE_TAG_STATES, reindex_tags
from filamentry.library.models import Model, Tag, TagName, TagProposal
from filamentry.library.records import (
    check_all_locked,
    lock_models,
    log,
    model_item,
    tag_item,
)
from filamentry.library.saved_searches import replace_in_searches, searches_with
from filamentry.library.text import clean_label, fold
from filamentry.library.traits import NAME_ORDER
from filamentry.library.undo_rows import TAG_ROWS, rows_of
from filamentry.library.undo_values import (
    is_there,
    saved_search_value,
    tag_itself,
    tag_unused,
    tag_value,
)

# The states in which the owner decided about the tag. A suggestion has no name in the list yet.
_DECIDED_STATES = (*VISIBLE_TAG_STATES, TagState.REJECTED)


def list_tags(session: Session) -> TagOverview:
    """Most used first, then A to Z. A tag without models stays until it is deleted."""
    uses: dict[str, list[Tag]] = defaultdict(list)
    in_library: dict[str, int] = defaultdict(int)

    for tag, is_archived in session.execute(
        select(Tag, Model.archived_at.is_not(None))
        .join(Model, Model.id == Tag.model_id)
        .where(Tag.state.in_(VISIBLE_TAG_STATES))
    ):
        uses[tag.key].append(tag)
        in_library[tag.key] += not is_archived

    names = session.scalars(
        select(TagName).order_by(TagName.label.collate(NAME_ORDER), TagName.id)
    ).all()
    waiting = session.scalar(
        select(func.count())
        .select_from(Tag)
        .join(Model, Model.id == Tag.model_id)
        .where(Tag.state == TagState.SUGGESTED, Model.archived_at.is_(None))
    )
    tags = [
        TagInfo(
            id=name.id,
            name=name.label,
            version=name.version,
            models=in_library[name.key],
            added_by=_added_by(uses[name.key]),
            is_sample=any(tag.origin == SuggestionOrigin.SAMPLE_AI for tag in uses[name.key]),
        )
        for name in names
    ]

    return TagOverview(
        tags=tuple(sorted(tags, key=lambda tag: -tag.models)), suggestions_waiting=waiting or 0
    )


def _added_by(uses: Sequence[Tag]) -> TagAddedBy:
    """The four values of D1, "AI tags". A suggestion from a fixed rule is no AI."""
    from_ai = [
        tag for tag in uses if tag.origin in (SuggestionOrigin.AI, SuggestionOrigin.SAMPLE_AI)
    ]

    if not from_ai:
        return TagAddedBy.YOU

    if len(from_ai) < len(uses):
        return TagAddedBy.YOU_AND_AI

    # "Keep" locks the tag, and turns "by itself" into "you accepted".
    is_automatic = any(
        tag.applied_by == TagAppliedBy.AUTOMATIC and tag.state != TagState.LOCKED for tag in from_ai
    )

    return TagAddedBy.AI_AUTOMATIC if is_automatic else TagAddedBy.AI_ACCEPTED


def create_tag(session: Session, actor: Actor, name: str) -> SavedChange:
    name = clean_label(name, "A tag")
    _check_name_is_free(session, name, None)
    tag_id = new_id()
    before = rows_of(session, tag_names=[tag_id])
    tag = TagName(id=tag_id, key=fold(name), label=name)
    session.add(tag)
    session.flush()
    item = tag_item(tag)
    words = history_names_text.named_added(item)
    event_id = log(
        session,
        actor,
        "tag.created",
        item,
        words.sentence,
        words.detail,
        models=[],
        before=before,
        changes={"name": change(None, name)},
        changed_values=[tag_itself(tag_id)],
        undo_also_needs=[tag_unused(name)],
    )

    return SavedChange(tag_id, event_id)


def rename_tag(
    session: Session, actor: Actor, tag_id: UUID, name: str, *, version: int
) -> SavedChange:
    """On every model, archived ones too. A name in use is refused; the page offers to merge."""
    name = clean_label(name, "A tag")
    locked = _lock_decided(session, tag_id)
    tag = _get(session, tag_id, lock=True)
    models = _with_tag(session, locked, tag.key)
    tag.check_version(version)

    if tag.label == name:
        return SavedChange(tag_id)

    _check_name_is_free(session, name, tag_id)
    before = rows_of(session, locked, tables=TAG_ROWS, tag_names=[tag_id])
    old_key, old_name = tag.key, tag.label
    tag.label = name
    tag.key = fold(name)
    _give_other_tag(session, locked, old_key, tag)
    item = tag_item(tag)
    words = history_names_text.named_renamed(item, old_name)
    event_id = log(
        session,
        actor,
        "tag.renamed",
        item,
        words.sentence,
        words.detail,
        models=[model_item(model) for model in models.values()],
        before=before,
        changes={"name": change(old_name, name)},
        changed_values=[
            tag_itself(tag_id),
            *_values(locked, old_name, name),
        ],
        # A model that got either name since would be left with a tag that isn't in the list.
        undo_also_needs=[tag_unused(old_name), tag_unused(name)],
    )

    return SavedChange(tag_id, event_id, len(models))


def merge_tags(session: Session, actor: Actor, tag_id: UUID, into_id: UUID) -> SavedChange:
    """Every model with the first gets the other one, which keeps its spelling."""
    if tag_id == into_id:
        raise ConflictError("Pick another tag to merge into.", code="same_name")

    locked = _lock_decided(session, tag_id)
    # Both in one order, so that two merges can't wait for each other.
    both = {one: _get(session, one, lock=True) for one in sorted((tag_id, into_id))}
    tag, into = both[tag_id], both[into_id]
    models = _with_tag(session, locked, tag.key)
    search_ids = searches_with(session, tag_id)
    before = rows_of(
        session, locked, tables=TAG_ROWS, tag_names=[tag_id], saved_searches=search_ids
    )
    item, into_item = tag_item(tag), tag_item(into)
    session.delete(tag)
    _give_other_tag(session, locked, tag.key, into)
    replace_in_searches(session, search_ids, tag_id, into_id, into.label)
    words = history_names_text.named_merged(item, into_item, len(models))
    event_id = log(
        session,
        actor,
        "tag.merged",
        into_item,
        words.sentence,
        words.detail,
        models=[model_item(model) for model in models.values()],
        before=before,
        items=[item, into_item],
        changed_values=[
            tag_itself(tag_id),
            *_values(locked, tag.label, into.label),
            *[saved_search_value(search_id) for search_id in search_ids],
        ],
        undo_also_needs=[is_there(into_id)],
        ends_undo={is_there(tag_id): CHANGED_SINCE, tag_unused(into.label): CHANGED_SINCE},
    )

    return SavedChange(into_id, event_id, len(models))


def delete_tag(session: Session, actor: Actor, tag_id: UUID) -> SavedChange:
    """Takes it off every model, as if the owner removed it there: AI doesn't add it again."""
    locked = _lock_decided(session, tag_id)
    tag = _get(session, tag_id, lock=True)
    models = _with_tag(session, locked, tag.key)
    before = rows_of(session, models, tables=TAG_ROWS, tag_names=[tag_id])
    item = tag_item(tag)

    for one in _on_models(session, models, tag.key, VISIBLE_TAG_STATES):
        one.state = TagState.REJECTED
        one.applied_by = None
        one.owner_changed_at = utc_now()

    session.delete(tag)
    reindex_tags(session, models)
    words = history_names_text.named_deleted(item, len(models))
    event_id = log(
        session,
        actor,
        "tag.deleted",
        item,
        words.sentence,
        words.detail,
        models=[model_item(model) for model in models.values()],
        before=before,
        changed_values=[tag_itself(tag_id), *_values(models, tag.label)],
        ends_undo={is_there(tag_id): CHANGED_SINCE},
    )

    return SavedChange(tag_id, event_id, len(models))


# --- Helpers ------------------------------------------------------------------------------------


def _get(session: Session, tag_id: UUID, *, lock: bool = False) -> TagName:
    if lock:
        session.flush()

    tag = session.get(TagName, tag_id, with_for_update=lock, populate_existing=lock)

    if tag is None:
        raise NotFoundError("This tag doesn't exist any more.")

    return tag


def _lock_decided(session: Session, tag_id: UUID) -> dict[UUID, Model]:
    """The models that have the tag or refused it, also archived ones, locked before the tag."""
    decided = (
        select(Tag.model_id)
        .join(TagName, TagName.key == Tag.key)
        .where(TagName.id == tag_id, Tag.state.in_(_DECIDED_STATES))
    )

    return lock_models(session, session.scalars(decided))


def _with_tag(session: Session, locked: dict[UUID, Model], key: str) -> dict[UUID, Model]:
    """Those of the locked models that have the tag: only these count as changed.

    Call it when the tag is locked too. Refused when another model got or refused it meanwhile.
    """
    decided = session.execute(
        select(Tag.model_id, Tag.state).where(Tag.key == key, Tag.state.in_(_DECIDED_STATES))
    )
    states = {row.model_id: row.state for row in decided}
    check_all_locked(locked, states)

    return {
        model_id: model
        for model_id, model in locked.items()
        if states.get(model_id) in VISIBLE_TAG_STATES
    }


def _on_models(
    session: Session, models: dict[UUID, Model], key: str, states: Sequence[TagState]
) -> Sequence[Tag]:
    return session.scalars(
        select(Tag).where(Tag.model_id.in_(models), Tag.key == key, Tag.state.in_(states))
    ).all()


def _give_other_tag(
    session: Session, models: dict[UUID, Model], old_key: str, new: TagName
) -> None:
    """Turns the tag with ``old_key`` into ``new`` on each of these models.

    A model that refused the old word refuses the new one, unless it has its own answer to that.
    """
    now = utc_now()
    new_key, new_label = new.key, new.label
    present = {
        tag.model_id: tag
        for tag in session.scalars(select(Tag).where(Tag.model_id.in_(models), Tag.key == new_key))
        if new_key != old_key
    }
    changed = set()

    for tag in _on_models(session, models, old_key, _DECIDED_STATES):
        other = present.get(tag.model_id)
        is_refused = tag.state == TagState.REJECTED

        if is_refused and other is not None:
            continue

        changed.add(tag.model_id)

        if other is not None and other.state in VISIBLE_TAG_STATES:
            # It has both: the doubles become one.
            session.delete(tag)
            continue

        if other is not None:
            # Only suggested or refused so far; now it is the owner's own word.
            session.delete(other)
            session.flush()

        tag.key = new_key
        tag.label = new_label

        if not is_refused:
            tag.owner_changed_at = now

    # What was decided about the old word was about this tag.
    session.execute(
        update(TagProposal)
        .where(TagProposal.model_id.in_(changed), TagProposal.key == old_key)
        .values(key=new_key)
        .execution_options(synchronize_session="fetch")
    )
    reindex_tags(session, models)


def _values(models: dict[UUID, Model], *names: str) -> list[str]:
    return list(dict.fromkeys(tag_value(model_id, name) for model_id in models for name in names))


def _check_name_is_free(session: Session, name: str, own_id: UUID | None) -> None:
    other = session.scalar(select(TagName).where(TagName.key == fold(name), TagName.id != own_id))

    if other is not None:
        raise ConflictError(
            f"There is already a tag “{other.label}”.",
            code="name_taken",
            context={"id": str(other.id), "name": other.label, "version": other.version},
        )
