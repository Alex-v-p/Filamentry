"""Tags and their state per model. The owner's decision survives reruns and reseeding."""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum, auto
from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP, ActivityOutcome, Actor, ActorType
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.library import history_text
from filamentry.library.contracts import (
    SuggestionOrigin,
    TagAppliedBy,
    TagState,
    TagSuggestion,
)
from filamentry.library.indexing import VISIBLE_TAG_STATES, reindex
from filamentry.library.models import Model, Tag, TagProposal
from filamentry.library.records import get_model, model_item
from filamentry.library.tag_history import (
    TagChange,
    TagsChange,
    find_tag,
    known_tag,
    log_rejected,
    log_tag,
    log_turned_down,
    snapshot,
    tag_change,
    visible_labels,
)
from filamentry.library.text import clean_label, fold


def _add(session: Session, model: Model, label: str) -> TagChange | None:
    label = clean_label(label, "A tag")
    tag = find_tag(session, model.id, fold(label))

    if tag is not None and tag.state in VISIBLE_TAG_STATES:
        return None

    before = snapshot(tag)

    if tag is None:
        tag = Tag(model_id=model.id, key=fold(label))
        session.add(tag)

    tag.label = label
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

    reindex(session, model.id)
    # A tag that was added and taken away again in the same request is no news.
    both = {tag.key for tag in added} & {tag.key for tag in removed}

    return TagsChange(
        added=[tag for tag in added if tag.key not in both],
        removed=[tag for tag in removed if tag.key not in both and tag.was_visible],
        turned_down=[tag for tag in removed if tag.key not in both and not tag.was_visible],
        old_labels=old_labels,
        new_labels=visible_labels(session, model.id),
    )


def add_tag(session: Session, actor: Actor, model_id: UUID, label: str) -> None:
    """The owner types a tag. It also overrides an earlier rejection or an open suggestion."""
    model = get_model(session, model_id, lock=True)
    changed = apply_tags(session, model, add=[label], remove=[])

    if changed is not None:
        log_tag(
            session,
            actor,
            "tag.added",
            model,
            known_tag(session, model, label),
            changed.words(model_item(model)),
            changes=changed.changes(),
            facts=changed.facts(),
            can_undo=True,
        )


def remove_tag(session: Session, actor: Actor, model_id: UUID, label: str) -> None:
    """Removes a tag, also one that a proposal put there. It does not come back by itself."""
    model = get_model(session, model_id, lock=True)
    changed = apply_tags(session, model, add=[], remove=[label])

    if changed is None:
        return

    if changed.removed:
        log_tag(
            session,
            actor,
            "tag.removed",
            model,
            known_tag(session, model, label),
            changed.words(model_item(model)),
            changes=changed.changes(),
            facts=changed.facts(),
            can_undo=True,
        )

    log_turned_down(session, actor, model, changed)


def set_tag_lock(session: Session, actor: Actor, model_id: UUID, label: str, locked: bool) -> None:
    model = get_model(session, model_id, lock=True)
    tag = find_tag(session, model.id, fold(label))

    if tag is None or tag.state not in VISIBLE_TAG_STATES:
        raise NotFoundError("This model does not have that tag.")

    if locked == (tag.state == TagState.LOCKED):
        return

    before = snapshot(tag)

    if locked:
        tag.state = TagState.LOCKED
    else:
        tag.state = TagState.ACCEPTED if tag.proposal_id else TagState.MANUAL

    tag.owner_changed_at = utc_now()
    log_tag(
        session,
        actor,
        "tag.locked" if locked else "tag.unlocked",
        model,
        tag,
        history_text.tag_kept(model_item(model), tag.label, locked),
        changes={"locked": change(not locked, locked)},
        facts={tag.key: change(before, snapshot(tag))},
        can_undo=True,
    )


def is_same_tag(first: str, second: str) -> bool:
    """Whether two spellings are one tag here: capitals, accents and spacing do not count."""
    return fold(first) == fold(second)


def _is_from_ai(origin: str | None) -> bool:
    return origin in (SuggestionOrigin.AI, SuggestionOrigin.SAMPLE_AI)


def suggest_tag(session: Session, suggestion: TagSuggestion) -> bool:
    """Stores a suggestion and returns whether there is something for the owner to decide.

    False means the owner already did: the tag is on the model, or he refused or removed it.
    A suggestion from AI gets its history entry from the AI module, which knows the run behind it.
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
    known = find_tag(session, model.id, key)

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

    if not _is_from_ai(suggestion.origin):
        log_tag(
            session,
            APP,
            "tag.suggested",
            model,
            tag,
            history_text.tag_suggested(model_item(model), tag.label),
            changes={},
            facts={key: change(None, snapshot(tag))},
            can_undo=False,
            outcome=ActivityOutcome.PROPOSED,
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
    logged_by_ai_module: bool = True,
) -> None:
    """Applies a decision on a suggested tag. Repeating it changes nothing.

    ``spelling`` is how the owner writes the accepted tag; another tag is refused.
    An AI actor is an automatic acceptance: it only settles a suggestion that is still open.
    Accepting a tag that the owner removed in the meantime is refused. Rejecting always works: it
    closes the suggestion and leaves alone what the owner chose himself.

    A decision on a suggestion from AI is one entry in the history, and the AI module writes it. Who
    decides without that module says so with ``logged_by_ai_module=False``.
    """
    proposal = session.get(TagProposal, proposal_id)

    if proposal is None:
        raise NotFoundError("This tag suggestion does not exist.")

    if spelling is not None and fold(spelling) != proposal.key:
        raise InvalidInputError("That is another tag, not another spelling of this one.")

    model = get_model(session, proposal.model_id, lock=True)
    session.refresh(proposal)
    tag = find_tag(session, model.id, proposal.key)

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

    before = snapshot(tag)
    old_labels = visible_labels(session, model.id)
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

    reindex(session, model.id)

    if not (logged_by_ai_module and _is_from_ai(proposal.origin)):
        _log_decision(session, actor, model, tag, tag_change(tag, before), old_labels)


def close_suggestion(session: Session, proposal_id: UUID) -> None:
    """The owner accepted a tag that the model already has, perhaps in another spelling.

    The suggestion is done and adds nothing. It doesn't count as refused either, so its spelling
    isn't listed among the rejected tags. The caller writes the history.
    """
    proposal = session.get(TagProposal, proposal_id)

    if proposal is None:
        raise NotFoundError("This tag suggestion does not exist.")

    model = get_model(session, proposal.model_id, lock=True)
    session.refresh(proposal)
    tag = find_tag(session, model.id, proposal.key)

    if tag is not None and tag.state == TagState.SUGGESTED:
        session.delete(tag)

    proposal.accepted = True
    proposal.decided_at = utc_now()
    session.flush()


def _log_decision(
    session: Session,
    actor: Actor,
    model: Model,
    tag: Tag,
    changed: TagChange,
    old_labels: Sequence[str],
) -> None:
    is_accepted = tag.state == TagState.ACCEPTED
    facts = {changed.key: change(changed.before, changed.after)}

    if not is_accepted and not changed.was_visible:
        log_rejected(session, actor, model, tag, facts)
        return

    # Turning down what was accepted before takes the tag off the model again.
    tags_change = TagsChange(
        added=[changed] if is_accepted else [],
        removed=[] if is_accepted else [changed],
        turned_down=[],
        old_labels=old_labels,
        new_labels=visible_labels(session, model.id),
    )
    item = model_item(model)
    log_tag(
        session,
        actor,
        "tag.accepted" if is_accepted else "tag.removed",
        model,
        tag,
        history_text.tag_accepted(item, tag.label) if is_accepted else tags_change.words(item),
        changes=tags_change.changes(),
        facts=facts,
        can_undo=not is_accepted,
    )
