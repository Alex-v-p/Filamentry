"""Tags and their state per model. The owner's decision survives reruns and reseeding."""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum, auto
from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor, ActorType
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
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


def _add(session: Session, actor: Actor, model: Model, label: str) -> bool:
    label = clean_label(label, "A tag")
    tag = _find(session, model.id, fold(label))

    if tag is not None and tag.state in VISIBLE_TAG_STATES:
        return False

    previous = tag.state if tag else None

    if tag is None:
        tag = Tag(model_id=model.id, key=fold(label))
        session.add(tag)

    tag.label = label
    tag.state = TagState.MANUAL
    tag.proposal_id = None
    tag.origin = None
    tag.applied_by = None
    tag.owner_changed_at = utc_now()
    _log_tag(session, actor, "added", model, tag, previous)

    return True


def _remove(session: Session, actor: Actor, model: Model, label: str) -> bool:
    tag = _find(session, model.id, fold(label))

    if tag is None or tag.state == TagState.REJECTED:
        return False

    previous = tag.state
    tag.state = TagState.REJECTED
    tag.applied_by = None
    tag.owner_changed_at = utc_now()
    _log_tag(session, actor, "removed", model, tag, previous)

    return True


def change_tags(
    session: Session, actor: Actor, model_id: UUID, add: Sequence[str], remove: Sequence[str]
) -> None:
    """Several tags of one model at once, so that its search index is rebuilt only once."""
    model = get_model(session, model_id, lock=True)
    added = [_add(session, actor, model, label) for label in add]
    removed = [_remove(session, actor, model, label) for label in remove]

    if any(added) or any(removed):
        reindex(session, model.id)


def add_tag(session: Session, actor: Actor, model_id: UUID, label: str) -> None:
    """The owner types a tag. It also overrides an earlier rejection or an open suggestion."""
    change_tags(session, actor, model_id, add=[label], remove=[])


def remove_tag(session: Session, actor: Actor, model_id: UUID, label: str) -> None:
    """Removes a tag, also one that a proposal put there. It does not come back by itself."""
    change_tags(session, actor, model_id, add=[], remove=[label])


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

    tag.owner_changed_at = utc_now()
    _log_tag(session, actor, "locked" if locked else "unlocked", model, tag, previous)


def is_same_tag(first: str, second: str) -> bool:
    """Whether two spellings are one tag here: capitals, accents and spacing do not count."""
    return fold(first) == fold(second)


def suggest_tag(session: Session, suggestion: TagSuggestion) -> bool:
    """Stores a suggestion and returns whether there is something for the owner to decide.

    False means the owner already did: the tag is on the model, or he refused or removed it.
    """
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
    known = _find(session, model.id, key)

    if known is not None:
        return known.state == TagState.SUGGESTED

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

    return True


class SuggestionOutcome(StrEnum):
    """What the owner's decision on a tag means for one suggestion of it."""

    ACCEPTED = auto()  # the tag is on the model because of this suggestion
    REJECTED = auto()  # he refused or removed the tag
    OVERTAKEN = auto()  # the tag is on the model, but not because of this suggestion


@dataclass(frozen=True)
class DecidedSuggestion:
    outcome: SuggestionOutcome
    label: str  # the tag as it is written on the model


def _outcome(tag: Tag, proposal: TagProposal) -> SuggestionOutcome:
    if tag.state == TagState.REJECTED:
        return SuggestionOutcome.REJECTED

    if proposal.accepted and tag.proposal_id == proposal.proposal_id:
        return SuggestionOutcome.ACCEPTED

    return SuggestionOutcome.OVERTAKEN


def decided_suggestions(
    session: Session, proposal_ids: Sequence[UUID]
) -> dict[UUID, DecidedSuggestion]:
    """Those of these suggestions that ask nothing any more, because their tag was decided."""
    rows = session.execute(
        select(TagProposal, Tag)
        .join(Tag, and_(Tag.model_id == TagProposal.model_id, Tag.key == TagProposal.key))
        .where(
            TagProposal.proposal_id.in_(proposal_ids),
            Tag.state != TagState.SUGGESTED,
        )
    )

    return {
        proposal.proposal_id: DecidedSuggestion(_outcome(tag, proposal), tag.label)
        for proposal, tag in rows
    }


def _is_owners_choice(tag: Tag, proposal: TagProposal) -> bool:
    """Whether the tag is there because of the owner, and not because of this suggestion."""
    if tag.state in (TagState.MANUAL, TagState.LOCKED):
        return True

    return (
        tag.state == TagState.ACCEPTED
        and tag.applied_by == TagAppliedBy.OWNER
        and tag.proposal_id != proposal.proposal_id
    )


def decide_tag(
    session: Session,
    actor: Actor,
    proposal_id: UUID,
    *,
    accept: bool,
    spelling: str | None = None,
) -> None:
    """Applies a decision on a suggested tag. Repeating it changes nothing.

    ``spelling`` is how the owner writes the accepted tag; another tag is refused.
    An AI actor is an automatic acceptance: it only settles a suggestion that is still open.
    Accepting a tag that the owner removed in the meantime is refused. Rejecting always works: it
    closes the suggestion and leaves alone what the owner chose himself.
    """
    proposal = session.get(TagProposal, proposal_id)

    if proposal is None:
        raise NotFoundError("This tag suggestion does not exist.")

    if spelling is not None and fold(spelling) != proposal.key:
        raise InvalidInputError("That is another tag, not another spelling of this one.")

    model = get_model(session, proposal.model_id, lock=True)
    session.refresh(proposal)
    tag = _find(session, model.id, proposal.key)

    if tag is None:
        raise NotFoundError("This tag suggestion does not exist.")

    automatic = actor.type is ActorType.AI

    if automatic and (proposal.accepted is not None or tag.state != TagState.SUGGESTED):
        return

    # A repeated request, for example from an old tab, must not undo what happened since.
    if proposal.accepted == accept:
        return

    now = utc_now()
    # The owner's own and locked tags already are what "accept" asks for, and stay their own.
    already_so = tag.state in VISIBLE_TAG_STATES if accept else tag.state == TagState.REJECTED
    seen_at = proposal.decided_at or proposal.created_at

    changed_since = tag.owner_changed_at is not None and tag.owner_changed_at > seen_at

    if accept and not already_so and changed_since:
        raise ConflictError(
            f"The tag “{tag.label}” was changed since it was suggested. Add or remove it by hand.",
            code="changed_since_suggested",
        )

    proposal.accepted = accept
    proposal.decided_at = now

    if already_so or (not accept and _is_owners_choice(tag, proposal)):
        return

    previous = tag.state
    tag.state = TagState.ACCEPTED if accept else TagState.REJECTED
    tag.proposal_id = proposal.proposal_id
    tag.origin = proposal.origin

    if accept and spelling is not None:
        tag.label = clean_label(spelling, "A tag")

    if accept:
        tag.applied_by = TagAppliedBy.AUTOMATIC if automatic else TagAppliedBy.OWNER
    else:
        tag.applied_by = None

    if not automatic:
        tag.owner_changed_at = now

    _log_tag(session, actor, "accepted" if accept else "rejected", model, tag, previous)
    reindex(session, model.id)
