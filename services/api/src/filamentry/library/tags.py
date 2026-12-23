"""Tags and their state per model. The owner's decision survives reruns and reseeding."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor, ActorType
from filamentry.core.errors import NotFoundError
from filamentry.library.contracts import TagAppliedBy, TagState, TagSuggestion
from filamentry.library.indexing import VISIBLE_TAG_STATES, reindex
from filamentry.library.models import Model, Tag, TagProposal
from filamentry.library.records import get_model, log
from filamentry.library.text import clean_label, fold


def _find(session: Session, model_id: UUID, key: str) -> Tag | None:
    return session.scalar(select(Tag).where(Tag.model_id == model_id, Tag.key == key))


def _log_tag(
    session: Session, actor: Actor, action: str, model: Model, tag: Tag, previous: str | None
) -> None:
    log(
        session,
        actor,
        f"tag.{action}",
        "model",
        model.id,
        f"Tag “{tag.label}” {action} on “{model.name}”",
        label=model.name,
        changes={"tag": {"from": previous, "to": tag.state, "label": tag.label}},
        ai=(
            {"proposal_id": str(tag.proposal_id), "origin": tag.origin} if tag.proposal_id else None
        ),
    )


def add_tag(session: Session, actor: Actor, model_id: UUID, label: str) -> None:
    """The owner types a tag. It also overrides an earlier rejection or an open suggestion."""
    model = get_model(session, model_id, lock=True)
    label = clean_label(label, "A tag")
    tag = _find(session, model.id, fold(label))

    if tag is not None and tag.state in VISIBLE_TAG_STATES:
        return

    previous = tag.state if tag else None

    if tag is None:
        tag = Tag(model_id=model.id, key=fold(label))
        session.add(tag)

    tag.label = label
    tag.state = TagState.MANUAL
    tag.proposal_id = None
    tag.origin = None
    tag.applied_by = None
    _log_tag(session, actor, "added", model, tag, previous)
    reindex(session, model.id)


def remove_tag(session: Session, actor: Actor, model_id: UUID, label: str) -> None:
    """Removes a tag, also one that a proposal put there. It does not come back by itself."""
    model = get_model(session, model_id, lock=True)
    tag = _find(session, model.id, fold(label))

    if tag is None or tag.state == TagState.REJECTED:
        return

    previous = tag.state
    tag.state = TagState.REJECTED
    tag.applied_by = None
    _log_tag(session, actor, "removed", model, tag, previous)
    reindex(session, model.id)


def set_tag_lock(session: Session, actor: Actor, model_id: UUID, label: str, locked: bool) -> None:
    model = get_model(session, model_id, lock=True)
    tag = _find(session, model.id, fold(label))

    if tag is None or tag.state not in VISIBLE_TAG_STATES:
        raise NotFoundError("This model does not have that tag.")

    if locked == (tag.state == TagState.LOCKED):
        return

    previous = tag.state

    if locked:
        tag.state = TagState.LOCKED
    else:
        tag.state = TagState.ACCEPTED if tag.proposal_id else TagState.MANUAL

    _log_tag(session, actor, "locked" if locked else "unlocked", model, tag, previous)


def suggest_tag(session: Session, suggestion: TagSuggestion) -> None:
    """Stores a pending suggestion. A tag the owner rejected, removed or locked stays decided."""
    model = get_model(session, suggestion.model_id, lock=True)
    label = clean_label(suggestion.tag, "A tag")
    key = fold(label)
    session.execute(
        insert(TagProposal)
        .values(
            proposal_id=suggestion.proposal_id,
            model_id=model.id,
            key=key,
            origin=suggestion.origin,
            evidence=suggestion.evidence,
        )
        .on_conflict_do_nothing()
    )

    # Any row for this tag means it is already there, already proposed or already refused.
    if _find(session, model.id, key) is not None:
        return

    tag = Tag(
        model_id=model.id,
        key=key,
        label=label,
        state=TagState.SUGGESTED,
        proposal_id=suggestion.proposal_id,
        origin=suggestion.origin,
    )
    session.add(tag)
    session.flush()
    log(
        session,
        Actor(ActorType.AI, suggestion.origin),
        "tag.suggested",
        "model",
        model.id,
        f"Suggested the tag “{label}” for “{model.name}”",
        label=model.name,
        ai={"proposal_id": str(suggestion.proposal_id), "origin": suggestion.origin},
    )


def decide_tag(session: Session, actor: Actor, proposal_id: UUID, *, accept: bool) -> None:
    """Applies a decision on a suggested tag. Repeating it changes nothing.

    An AI actor is an automatic acceptance: it only settles a suggestion that is still open.
    """
    proposal = session.get(TagProposal, proposal_id)

    if proposal is None:
        raise NotFoundError("This tag suggestion does not exist.")

    model = get_model(session, proposal.model_id, lock=True)
    tag = _find(session, model.id, proposal.key)

    if tag is None:
        raise NotFoundError("This tag suggestion does not exist.")

    automatic = actor.type is ActorType.AI

    if automatic and tag.state != TagState.SUGGESTED:
        return

    # The owner's own and locked tags already are what "accept" asks for, and stay their own.
    if accept and tag.state in VISIBLE_TAG_STATES:
        return

    if not accept and tag.state in (TagState.REJECTED, TagState.MANUAL, TagState.LOCKED):
        return

    previous = tag.state
    tag.state = TagState.ACCEPTED if accept else TagState.REJECTED
    tag.proposal_id = proposal.proposal_id
    tag.origin = proposal.origin

    if accept:
        tag.applied_by = TagAppliedBy.AUTOMATIC if automatic else TagAppliedBy.OWNER
    else:
        tag.applied_by = None

    _log_tag(session, actor, "accepted" if accept else "rejected", model, tag, previous)
    reindex(session, model.id)
