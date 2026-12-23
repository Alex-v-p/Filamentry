"""The tags of a model as the owner types, removes and keeps them.

Suggested tags are in ``tag_suggestions``. His decision survives reruns and reseeding.
"""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.library import history_text
from filamentry.library.contracts import TagState
from filamentry.library.indexing import VISIBLE_TAG_STATES, reindex_tags
from filamentry.library.models import Model, Tag
from filamentry.library.naming import keep_tag_name
from filamentry.library.records import get_model, model_item
from filamentry.library.tag_history import (
    TagChange,
    TagsChange,
    find_tag,
    known_tag,
    log_tag,
    log_turned_down,
    snapshot,
    tag_change,
    visible_labels,
)
from filamentry.library.text import fold
from filamentry.library.undo_rows import TAG_ROWS, rows_of

# As many as fit on a page about one model (D1, "Names").
MAX_TAGS = 50


def _add(session: Session, model: Model, label: str) -> TagChange | None:
    tag = find_tag(session, model.id, fold(label))

    if tag is not None and tag.state in VISIBLE_TAG_STATES:
        return None

    before = snapshot(tag)
    name = keep_tag_name(session, label)

    if tag is None:
        tag = Tag(model_id=model.id, key=name.key)
        session.add(tag)

    tag.label = name.label
    tag.state = TagState.MANUAL
    tag.proposal_id = None
    tag.origin = None
    tag.applied_by = None
    tag.owner_changed_at = utc_now()

    return tag_change(tag, before)


def _remove(session: Session, model: Model, label: str) -> TagChange | None:
    tag = find_tag(session, model.id, fold(label))

    if tag is None or tag.state == TagState.REJECTED:
        return None

    before = snapshot(tag)
    tag.state = TagState.REJECTED
    tag.applied_by = None
    tag.owner_changed_at = utc_now()

    return tag_change(tag, before)


def apply_tags(
    session: Session, model: Model, add: Sequence[str], remove: Sequence[str]
) -> TagsChange | None:
    """Changes several tags of a locked model, or None when it already was so.

    The caller writes the history: one entry for everything it does.
    """
    old_labels = visible_labels(session, model.id)
    added = [changed for label in add if (changed := _add(session, model, label))]
    removed = [changed for label in remove if (changed := _remove(session, model, label))]

    if not added and not removed:
        return None

    session.flush()
    new_labels = visible_labels(session, model.id)

    if added and len(new_labels) > MAX_TAGS:
        raise ConflictError(
            f"A model has at most {MAX_TAGS} tags. Remove one first.", code="too_many_tags"
        )

    reindex_tags(session, [model.id])
    # A tag that was added and taken away again in the same request is no news.
    both = {tag.key for tag in added} & {tag.key for tag in removed}

    return TagsChange(
        added=[tag for tag in added if tag.key not in both],
        removed=[tag for tag in removed if tag.key not in both and tag.was_visible],
        turned_down=[tag for tag in removed if tag.key not in both and not tag.was_visible],
        old_labels=old_labels,
        new_labels=new_labels,
    )


def add_tag(session: Session, actor: Actor, model_id: UUID, label: str) -> UUID | None:
    """The owner types a tag. It also overrides an earlier rejection or an open suggestion."""
    model = get_model(session, model_id, lock=True)
    before = rows_of(session, [model.id], tables=TAG_ROWS)
    changed = apply_tags(session, model, add=[label], remove=[])

    if changed is None:
        return None

    return log_tag(
        session,
        actor,
        "tag.added",
        model,
        known_tag(session, model, label),
        changed.words(model_item(model)),
        changes=changed.changes(),
        facts=changed.facts(),
        before=before,
    )


def remove_tag(session: Session, actor: Actor, model_id: UUID, label: str) -> UUID | None:
    """Removes a tag, also one that a proposal put there. It does not come back by itself."""
    model = get_model(session, model_id, lock=True)
    before = rows_of(session, [model.id], tables=TAG_ROWS)
    changed = apply_tags(session, model, add=[], remove=[label])
    event_id = None

    if changed is None:
        return None

    if changed.removed:
        event_id = log_tag(
            session,
            actor,
            "tag.removed",
            model,
            known_tag(session, model, label),
            changed.words(model_item(model)),
            changes=changed.changes(),
            facts=changed.facts(),
            before=before,
        )

    log_turned_down(session, actor, model, changed)

    return event_id


def set_tag_lock(
    session: Session, actor: Actor, model_id: UUID, label: str, locked: bool
) -> UUID | None:
    model = get_model(session, model_id, lock=True)
    tag = find_tag(session, model.id, fold(label))

    if tag is None or tag.state not in VISIBLE_TAG_STATES:
        raise NotFoundError("This model does not have that tag.")

    if locked == (tag.state == TagState.LOCKED):
        return None

    rows_before = rows_of(session, [model.id], tables=TAG_ROWS)
    before = snapshot(tag)

    if locked:
        tag.state = TagState.LOCKED
    else:
        tag.state = TagState.ACCEPTED if tag.proposal_id else TagState.MANUAL

    tag.owner_changed_at = utc_now()

    return log_tag(
        session,
        actor,
        "tag.locked" if locked else "tag.unlocked",
        model,
        tag,
        history_text.tag_kept(model_item(model), tag.label, locked),
        changes={"locked": change(not locked, locked)},
        facts={tag.key: change(before, snapshot(tag))},
        before=rows_before,
    )


def is_same_tag(first: str, second: str) -> bool:
    """Whether two spellings are one tag here: capitals, accents and spacing do not count."""
    return fold(first) == fold(second)
