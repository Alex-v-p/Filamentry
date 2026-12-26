"""What happened to the tags of a model, as the history needs it."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import CHANGED_SINCE, ActivityOutcome, Actor, LinkedItem
from filamentry.activity.sentences import change
from filamentry.library import history_text
from filamentry.library.history_text import Words
from filamentry.library.indexing import VISIBLE_TAG_STATES
from filamentry.library.models import Model, Tag
from filamentry.library.records import log, model_item
from filamentry.library.text import fold
from filamentry.library.undo_rows import Rows
from filamentry.library.undo_values import tag_unused, tag_value


def find_tag(session: Session, model_id: UUID, key: str) -> Tag | None:
    return session.scalar(select(Tag).where(Tag.model_id == model_id, Tag.key == key))


def snapshot(tag: Tag | None) -> dict[str, Any] | None:
    """Everything an undo needs to put the tag back as it was."""
    if tag is None:
        return None

    return {
        "label": tag.label,
        "state": str(tag.state),
        "proposal_id": str(tag.proposal_id) if tag.proposal_id else None,
        "origin": tag.origin,
        "applied_by": tag.applied_by,
    }


@dataclass(frozen=True)
class TagChange:
    """What happened to one tag of a model. ``before`` is None for a tag it never had."""

    key: str
    label: str
    before: dict[str, Any] | None
    after: dict[str, Any] | None

    @property
    def was_visible(self) -> bool:
        return self.before is not None and self.before["state"] in VISIBLE_TAG_STATES


def tag_change(tag: Tag, before: dict[str, Any] | None) -> TagChange:
    return TagChange(tag.key, tag.label, before, snapshot(tag))


@dataclass(frozen=True)
class TagsChange:
    """What happened to the tags of one model, with its visible tags before and after."""

    added: Sequence[TagChange]
    removed: Sequence[TagChange]
    # Only suggested so far: the model never had these.
    turned_down: Sequence[TagChange]
    old_labels: Sequence[str]
    new_labels: Sequence[str]

    def words(self, model: LinkedItem) -> Words:
        return history_text.tags_changed(
            model,
            [tag.label for tag in self.added],
            [tag.label for tag in self.removed],
            before=self.old_labels,
            after=self.new_labels,
        )

    def changes(self) -> dict[str, Any]:
        return {"tags": change(list(self.old_labels), list(self.new_labels))}

    def facts(self) -> dict[str, Any]:
        return {tag.key: change(tag.before, tag.after) for tag in (*self.added, *self.removed)}


def visible_labels(session: Session, model_id: UUID) -> list[str]:
    return list(
        session.scalars(
            select(Tag.label)
            .where(Tag.model_id == model_id, Tag.state.in_(VISIBLE_TAG_STATES))
            .order_by(Tag.key)
        )
    )


def log_tag(
    session: Session,
    actor: Actor,
    action: str,
    model: Model,
    tag: Tag,
    words: Words,
    *,
    changes: dict[str, Any],
    facts: dict[str, Any],
    before: Rows | None = None,
    outcome: ActivityOutcome = ActivityOutcome.SUCCEEDED,
) -> UUID:
    """Without the rows ``before`` the entry can't be undone."""
    item = model_item(model)

    return log(
        session,
        actor,
        action,
        item,
        words.sentence,
        words.detail,
        models=[item],
        before=before,
        changes=changes,
        facts=facts,
        changed_values=[tag_value(model.id, tag.label)],
        # A suggested or removed tag is no use of its name.
        ends_undo=(
            {tag_unused(tag.label): CHANGED_SINCE} if tag.state in VISIBLE_TAG_STATES else None
        ),
        can_undo=before is not None,
        outcome=outcome,
        ai=(
            {"proposal_id": str(tag.proposal_id), "origin": tag.origin} if tag.proposal_id else None
        ),
    )


def known_tag(session: Session, model: Model, label: str) -> Tag:
    tag = find_tag(session, model.id, fold(label))
    assert tag is not None  # noqa: S101 - it was changed a moment ago

    return tag


def log_rejected(
    session: Session,
    actor: Actor,
    model: Model,
    tag: Tag,
    facts: dict[str, Any],
    *,
    before: Rows | None = None,
) -> UUID:
    """The owner turned down a suggestion: the model never had the tag."""
    return log_tag(
        session,
        actor,
        "tag.rejected",
        model,
        tag,
        history_text.tag_rejected(model_item(model), tag.label),
        changes={},
        facts=facts,
        before=before,
        outcome=ActivityOutcome.REJECTED,
    )


def log_turned_down(session: Session, actor: Actor, model: Model, changed: TagsChange) -> None:
    """Suggestions that were refused by removing the tag, each with an entry of its own."""
    for one in changed.turned_down:
        facts = {one.key: change(one.before, one.after)}
        log_rejected(session, actor, model, known_tag(session, model, one.label), facts)
