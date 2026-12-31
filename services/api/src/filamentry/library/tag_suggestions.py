"""Suggested tags, from AI or a fixed rule, and what the owner decided about them."""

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
from filamentry.library.naming import keep_tag_name
from filamentry.library.records import get_model, log, model_item
from filamentry.library.tag_history import (
    TagChange,
    TagsChange,
    find_tag,
    log_rejected,
    log_tag,
    snapshot,
    tag_change,
    visible_labels,
)
from filamentry.library.text import clean_label, fold
from filamentry.library.undo_rows import TAG_ROWS, Rows, rows_of


def _is_from_ai(origin: str | None) -> bool:
    return origin in (SuggestionOrigin.AI, SuggestionOrigin.SAMPLE_AI)


def suggest_tag(session: Session, suggestion: TagSuggestion) -> bool:
    """Stores a suggestion and returns whether there is something for the owner to decide.

    False means the owner already did: the tag is on the model, he refused or removed it, or he
    keeps only his own tags there.
    A suggestion from AI gets its history entry from the AI module, which knows the run behind it.
    """
    model = get_model(session, suggestion.model_id, lock=True)

    if model.own_tags_only:
        return False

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
            outcome=ActivityOutcome.PROPOSED,
        )

    return True


class SuggestionOutcome(StrEnum):
    """What the owner's decision on a tag means for one suggestion of it."""

    ACCEPTED = auto()  # the tag is on the model because of this suggestion
    REJECTED = auto()  # he refused or removed the tag
    OVERTAKEN = auto()  # the tag is on the model, but not because of this suggestion
    ALREADY_THERE = auto()  # he accepted it while the model had the tag: nothing was added


@dataclass(frozen=True)
class DecidedSuggestion:
    outcome: SuggestionOutcome
    label: str  # the tag as it is written on the model


def _in_any_spelling(label: str) -> str:
    """The same for "wall mount" and "wallmount", which are two tags when he types them himself."""
    return fold(label).replace(" ", "")


def _tag_in_any_spelling(session: Session, model_id: UUID, label: str) -> str | None:
    """How the model has this tag, or None when it doesn't."""
    wanted = _in_any_spelling(label)
    labels = visible_labels(session, model_id)

    return next((one for one in labels if _in_any_spelling(one) == wanted), None)


def _outcome(tag: Tag, proposal: TagProposal) -> SuggestionOutcome:
    if tag.state == TagState.REJECTED:
        return SuggestionOutcome.REJECTED

    if proposal.accepted and tag.proposal_id == proposal.proposal_id:
        return SuggestionOutcome.ACCEPTED

    return SuggestionOutcome.ALREADY_THERE if proposal.accepted else SuggestionOutcome.OVERTAKEN


def decided_suggestions(
    session: Session, proposal_ids: Sequence[UUID]
) -> dict[UUID, DecidedSuggestion]:
    """Those of these suggestions that ask nothing any more, because their tag was decided."""
    rows = session.execute(
        select(TagProposal, Tag)
        .outerjoin(Tag, and_(Tag.model_id == TagProposal.model_id, Tag.key == TagProposal.key))
        .where(TagProposal.proposal_id.in_(proposal_ids))
    )
    decided = {}

    for proposal, tag in rows:
        if tag is not None and tag.state != TagState.SUGGESTED:
            decided[proposal.proposal_id] = DecidedSuggestion(_outcome(tag, proposal), tag.label)
        elif tag is None and proposal.accepted:
            # Closed because the model had it in another spelling: see ``close_suggestion``.
            existing = _tag_in_any_spelling(session, proposal.model_id, proposal.key)
            decided[proposal.proposal_id] = DecidedSuggestion(
                SuggestionOutcome.ALREADY_THERE, existing or proposal.key
            )

    return decided


def open_suggestions(session: Session, model_id: UUID | None = None) -> list[UUID]:
    """The suggestions that wait for a decision, also again after a decision was undone."""
    query = (
        select(TagProposal.proposal_id)
        .join(Tag, and_(Tag.model_id == TagProposal.model_id, Tag.key == TagProposal.key))
        .where(TagProposal.accepted.is_(None), Tag.state == TagState.SUGGESTED)
    )

    if model_id is not None:
        query = query.where(TagProposal.model_id == model_id)

    return list(session.scalars(query))


def is_as_accepted(session: Session, proposal_id: UUID) -> bool:
    """Whether the tag is still as accepting this suggestion left it, for example not locked since.

    Its ``owner_changed_at`` is that of the acceptance as long as he didn't touch it again.
    """
    proposal = session.get(TagProposal, proposal_id)

    if proposal is None or not proposal.accepted:
        return False

    tag = find_tag(session, proposal.model_id, proposal.key)

    return (
        tag is not None
        and tag.state == TagState.ACCEPTED
        and tag.proposal_id == proposal_id
        and tag.owner_changed_at == proposal.decided_at
    )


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
) -> UUID | None:
    """Applies a decision on a suggested tag. Repeating it changes nothing.

    Returns the entry that this module wrote. Undoing it brings the suggestion back as suggested.
    None: nothing on the model had to change, or the AI module writes the entry.

    ``spelling`` is how the owner writes the accepted tag; another tag is refused.
    An AI actor is an automatic acceptance: it only settles a suggestion that is still open.
    Accepting a tag that the owner removed in the meantime is refused. Rejecting always works: it
    closes the suggestion and leaves alone what the owner chose himself.

    Accepting a tag that the model has already, also as "wallmount" beside "wall mount", adds
    nothing and closes the suggestion. The AI module looks for that itself.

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
    was_closed = tag is None and proposal.accepted is True

    # A repeated request, for example from an old tab, must not undo what happened since.
    if proposal.accepted == accept or was_closed:
        return None

    if tag is None:
        raise NotFoundError("This tag suggestion does not exist.")

    automatic = actor.type is ActorType.AI

    if automatic and (
        model.own_tags_only or proposal.accepted is not None or tag.state != TagState.SUGGESTED
    ):
        return None

    is_logged_here = not (logged_by_ai_module and _is_from_ai(proposal.origin))

    if accept and is_logged_here:
        existing = _tag_in_any_spelling(session, model.id, proposal.key)

        if existing is not None:
            _accept_as_it_is(session, actor, model, proposal, spelling or tag.label, existing)
            # Nothing on the model changed, so there is nothing to undo there (D9).
            return None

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

    rows_before = rows_of(session, [model.id], tables=TAG_ROWS)
    proposal.accepted = accept
    proposal.decided_at = now

    if already_so or (not accept and _is_owners_choice(tag, proposal)):
        return None

    before = snapshot(tag)
    old_labels = visible_labels(session, model.id)
    tag.state = TagState.ACCEPTED if accept else TagState.REJECTED
    tag.proposal_id = proposal.proposal_id
    tag.origin = proposal.origin

    if accept:
        tag.label = keep_tag_name(session, spelling or tag.label).label
        tag.applied_by = TagAppliedBy.AUTOMATIC if automatic else TagAppliedBy.OWNER
    else:
        tag.applied_by = None

    if not automatic:
        tag.owner_changed_at = now

    reindex(session, model.id)

    if not is_logged_here:
        return None

    changed = tag_change(tag, before)

    return _log_decision(session, actor, model, tag, changed, old_labels, rows_before)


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


def _accept_as_it_is(
    session: Session,
    actor: Actor,
    model: Model,
    proposal: TagProposal,
    label: str,
    existing: str,
) -> None:
    """``existing`` is how the model has the tag. Nothing on the model changes."""
    close_suggestion(session, proposal.proposal_id)
    item = model_item(model)
    words = history_text.tag_accepted_that_was_there(item, label, existing)
    log(
        session,
        actor,
        "tag.accepted",
        item,
        words.sentence,
        words.detail,
        models=[item],
        can_undo=False,
        ai={"proposal_id": str(proposal.proposal_id), "origin": proposal.origin},
    )


def _log_decision(
    session: Session,
    actor: Actor,
    model: Model,
    tag: Tag,
    changed: TagChange,
    old_labels: Sequence[str],
    before: Rows,
) -> UUID:
    is_accepted = tag.state == TagState.ACCEPTED
    facts = {changed.key: change(changed.before, changed.after)}

    if not is_accepted and not changed.was_visible:
        return log_rejected(session, actor, model, tag, facts, before=before)

    # Turning down what was accepted before takes the tag off the model again.
    tags_change = TagsChange(
        added=[changed] if is_accepted else [],
        removed=[] if is_accepted else [changed],
        turned_down=[],
        old_labels=old_labels,
        new_labels=visible_labels(session, model.id),
    )
    item = model_item(model)

    return log_tag(
        session,
        actor,
        "tag.accepted" if is_accepted else "tag.removed",
        model,
        tag,
        history_text.tag_accepted(item, tag.label) if is_accepted else tags_change.words(item),
        changes=tags_change.changes(),
        facts=facts,
        before=before,
    )
