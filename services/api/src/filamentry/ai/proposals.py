"""Suggestions waiting for the owner, and what he decided about them.

A suggestion stores the value it was based on, so a later owner edit is never overwritten. A value
he rejected or undid is not suggested again.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import CHANGED_SINCE, OWNER, Actor, ActorType
from filamentry.ai import library_port, new_proposals, proposal_history, tag_closing
from filamentry.ai.answers import LibraryFilter, PlateFilter
from filamentry.ai.contracts import (
    ProposalKind,
    ProposalStatus,
    SuggestionMaker,
    SuggestionState,
)
from filamentry.ai.history_text import already_has
from filamentry.ai.library_port import (
    ModelFacts,
    SuggestionOutcome,
    current_value,
    existing_tag,
    has_tag,
    normalise,
    tag_suggestion,
)
from filamentry.ai.models import Proposal, Run, Suggestion
from filamentry.ai.schemas_tags import ChangedSince, SuggestionDecision
from filamentry.core.clock import utc_now
from filamentry.core.correlation import correlation
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.core.ids import new_id
from filamentry.core.undo import UndoEffect
from filamentry.library import service as library

# As long as the library's own tags may be.
MAX_TAG_LENGTH = 300


def get(session: Session, proposal_id: UUID, *, lock: bool = False) -> Proposal:
    proposal = session.get(Proposal, proposal_id, with_for_update=lock, populate_existing=lock)

    if proposal is None:
        raise NotFoundError("This suggestion does not exist.")

    return proposal


def list_proposals(
    session: Session,
    *,
    status: ProposalStatus | None,
    kind: ProposalKind | None,
    model_id: UUID | None,
    limit: int,
    offset: int,
) -> tuple[list[Proposal], int]:
    tag_closing.close_all_decided(session, model_id)
    query = select(Proposal)

    if status is not None:
        query = query.where(Proposal.status == status)

    if kind is not None:
        query = query.where(Proposal.kind == kind)

    if model_id is not None:
        query = query.where(Proposal.model_id == model_id)

    total = session.execute(select(func.count()).select_from(query.subquery())).scalar_one()
    rows = session.execute(
        query.order_by(Proposal.created_at.desc(), Proposal.id.desc()).limit(limit).offset(offset)
    ).scalars()

    return list(rows), total


def _library_id(proposal: Proposal) -> UUID:
    """The id of a tag suggestion in the library; other kinds have none."""
    if proposal.library_proposal_id is None:
        raise ConflictError("This suggestion is not a tag.", code="not_a_tag")

    return proposal.library_proposal_id


def _changed_since_suggested() -> ConflictError:
    return ConflictError(
        "This changed after the suggestion was made. Look at the current value and ask again.",
        code="changed_since_suggested",
    )


def _reject_tag(session: Session, actor: Actor, proposal: Proposal) -> None:
    """Turns the tag down in the library, unless the owner settled it there: that stays."""
    library_id = _library_id(proposal)

    if library_id not in library_port.decided_tags(session, [library_id]):
        library.decide_tag(session, actor, library_id, accept=False)


def _is_edited_tag(proposal: Proposal, value: str) -> bool:
    """Whether the owner made another tag of it, and not just another spelling."""
    return normalise(ProposalKind.TAG, value) != proposal.normalised


def _tag_already_there(session: Session, proposal: Proposal, value: Any) -> str | None:
    """The chosen tag as the model has it by now, perhaps in another spelling."""
    if proposal.kind != ProposalKind.TAG or proposal.model_id is None:
        return None

    can_accept = [ProposalStatus.PENDING]

    # Superseded: the owner typed the suggested tag himself. That says nothing about another word.
    if not _is_edited_tag(proposal, value):
        can_accept.append(ProposalStatus.SUPERSEDED)

    if proposal.status not in can_accept:
        return None

    return existing_tag(library.model_context(session, proposal.model_id), value)


def _accept_as_it_is(
    session: Session, actor: Actor, proposal: Proposal, value: str, existing: str
) -> None:
    """The model has this tag already: nothing is added, and the suggestion counts as accepted."""
    is_edited = _is_edited_tag(proposal, value)

    with correlation(proposal.correlation_id):
        if is_edited:
            # The owner chose another word for it, so the suggested one won't come back.
            _reject_tag(session, actor, proposal)
        else:
            # The library can see two tags there, such as "wall mount" and "wallmount".
            library.close_suggestion(session, _library_id(proposal))

        proposal.status = ProposalStatus.ACCEPTED
        proposal.accepted_value = {"tag": value}
        proposal.existing_tag = existing
        proposal.decided_at = utc_now()
        session.flush()
        proposal_history.tag_was_there(session, actor, proposal, value, is_edited=is_edited)


def message_about(proposal: Proposal) -> str | None:
    """What the page tells the owner when accepting changed nothing."""
    return None if proposal.existing_tag is None else already_has(proposal.existing_tag)


def _apply(session: Session, actor: Actor, proposal: Proposal, value: str) -> None:
    """Writes an accepted value through the module that owns it."""
    kind = ProposalKind(proposal.kind)

    if kind is ProposalKind.SEARCH_FILTER or proposal.model_id is None:
        return

    if kind is ProposalKind.DESCRIPTION:
        library.set_description(
            session,
            actor,
            proposal.model_id,
            value,
            based_on=proposal.based_on["text"],
            proposal_id=proposal.id,
        )

        return

    context = library.model_context(session, proposal.model_id)

    if kind is ProposalKind.SUMMARY:
        # An accepted summary lives in this module: it is AI text, marked as such.
        if current_value(session, kind, context) != proposal.based_on:
            raise _changed_since_suggested()

        return

    if has_tag(context, value):
        raise _changed_since_suggested()

    suggested = proposal.value["tag"]

    if not library.is_same_tag(value, suggested):
        # An edited tag: the suggested one is turned down and the owner's wording added.
        _reject_tag(session, actor, proposal)
        proposal.library_proposal_id = new_id()
        library.suggest_tag(
            session,
            tag_suggestion(
                proposal.provider_kind,
                proposal.model_id,
                value,
                proposal.evidence,
                proposal.library_proposal_id,
            ),
        )

    library.decide_tag(session, actor, _library_id(proposal), accept=True, spelling=value)

    # A locked or earlier removed tag is silently kept away by the library.
    if not has_tag(library.model_context(session, proposal.model_id), value):
        raise ConflictError("The library did not add this tag.", code="tag_not_added")


def _changes_something(session: Session, proposal: Proposal, chosen: Any) -> bool:
    """False when the owner typed the very same description himself since."""
    if proposal.kind != ProposalKind.DESCRIPTION or proposal.model_id is None:
        return True

    return bool(library.model_context(session, proposal.model_id).description != chosen)


type EditedValue = str | LibraryFilter | PlateFilter


def _chosen_value(proposal: Proposal, value: EditedValue | None) -> Any:
    """What accepting would apply: the owner's edit, or else the suggestion as it is."""
    original = next(iter(proposal.value.values()))

    if value is None:
        return original

    if proposal.kind == ProposalKind.SEARCH_FILTER:
        expected = proposal.based_on.get("filter_type")

        if isinstance(value, LibraryFilter | PlateFilter) and type(value).__name__ == expected:
            return value.model_dump(mode="json", exclude_defaults=True)
    elif isinstance(value, str) and value.strip():
        if proposal.kind == ProposalKind.TAG and len(value.strip()) > MAX_TAG_LENGTH:
            raise InvalidInputError(f"A tag can have at most {MAX_TAG_LENGTH} characters.")

        return value.strip()

    raise InvalidInputError("This suggestion cannot be edited like that.")


def decide(
    session: Session,
    actor: Actor,
    proposal_id: UUID,
    *,
    accept: bool,
    value: EditedValue | None = None,
    automatic: bool = False,
) -> Proposal:
    """Accepts (optionally edited) or rejects. The same decision again changes nothing.

    A tag that the owner decided in the library stays as he left it there: that closes the
    suggestion, and turning down a waiting suggestion never conflicts. Accepting a tag that the
    model has by now adds nothing; ``message_about`` then says so.
    """
    proposal = get(session, proposal_id, lock=True)
    wanted = ProposalStatus.ACCEPTED if accept else ProposalStatus.REJECTED
    kind = ProposalKind(proposal.kind)
    chosen = _chosen_value(proposal, value if accept else None)
    tag_closing.reopen_if_undone(session, proposal)

    is_waiting_tag = kind is ProposalKind.TAG and proposal.status == ProposalStatus.PENDING

    if is_waiting_tag and not _is_edited_tag(proposal, chosen):
        tag_closing.close_decided(session, [proposal])

        if not accept and proposal.status != ProposalStatus.PENDING:
            return proposal

    if proposal.status == wanted:
        accepted = next(iter((proposal.accepted_value or {}).values()), None)

        if not accept or value is None or accepted == chosen:
            return proposal

    # There is nothing left to turn down.
    if not accept and proposal.status in (ProposalStatus.SUPERSEDED, ProposalStatus.UNDONE):
        return proposal

    existing = _tag_already_there(session, proposal, chosen) if accept else None

    if existing is not None:
        _accept_as_it_is(session, actor, proposal, chosen, existing)

        return proposal

    if proposal.status != ProposalStatus.PENDING:
        raise ConflictError("This suggestion was already decided.", code="already_decided")

    # A decision about a model is a step of its run in the history.
    with correlation(proposal.correlation_id):
        is_news = not accept or _changes_something(session, proposal, chosen)

        if accept:
            _apply(session, actor, proposal, chosen)
            (field,) = proposal.value
            proposal.accepted_value = {field: chosen}
        elif kind is ProposalKind.TAG:
            _reject_tag(session, actor, proposal)

        proposal.status = wanted
        proposal.automatic = automatic
        proposal.decided_at = utc_now()
        session.flush()

        # Filters belong to no model and change nothing, so they have no entry (D9).
        if kind is ProposalKind.SEARCH_FILTER:
            return proposal

        if not accept:
            proposal_history.rejected(session, actor, proposal)
        elif kind is ProposalKind.TAG:
            proposal_history.tag_accepted(session, actor, proposal, chosen)
        elif is_news:
            proposal_history.text_accepted(session, actor, proposal, chosen)

    return proposal


def undo(session: Session, actor: Actor, proposal_id: UUID) -> Proposal:
    """Takes back a tag that was accepted, by hand or automatically."""
    proposal = get(session, proposal_id, lock=True)
    tag_closing.reopen_if_undone(session, proposal)

    if proposal.status == ProposalStatus.UNDONE:
        return proposal

    if proposal.status != ProposalStatus.ACCEPTED or proposal.kind != ProposalKind.TAG:
        raise ConflictError("Only an accepted tag can be undone here.", code="not_undoable")

    if proposal.existing_tag is not None:
        raise ConflictError(
            "This suggestion added nothing. Change the tag on the model.", code="not_undoable"
        )

    assert proposal.model_id is not None  # noqa: S101 - every tag is for a model
    tag = proposal.accepted_value["tag"] if proposal.accepted_value else proposal.value["tag"]

    decided = library_port.decided_tags(session, [_library_id(proposal)]).get(_library_id(proposal))

    if (
        decided is not None
        and decided.outcome is SuggestionOutcome.ACCEPTED
        and not library.is_same_tag(decided.label, tag)
    ):
        raise _renamed_since()

    with correlation(proposal.correlation_id):
        before = library.model_context(session, proposal.model_id)
        was_as_accepted = library.is_as_accepted(session, _library_id(proposal))

        # ASSUMPTION(library-undo): rejecting an accepted suggestion removes the tag it added.
        library.decide_tag(session, actor, _library_id(proposal), accept=False)

        if has_tag(library.model_context(session, proposal.model_id), tag):
            raise ConflictError(
                "The library kept the tag. Remove it on the model.", code="tag_not_removed"
            )

        proposal.status = ProposalStatus.UNDONE
        proposal.decided_at = utc_now()
        session.flush()

        # He may have removed the tag himself already, which has its own entry.
        if has_tag(before, tag):
            proposal_history.tag_undone(
                session,
                actor,
                proposal,
                tag,
                before=before.tags,
                was_as_accepted=was_as_accepted,
            )

    return proposal


# ── Suggested tags (``Suggestion``) ─────────────────────────────────────────────────────────────
#
# In the notes of a suggestion.
_LIBRARY_EVENT = "library_event_id"  # the entry of the library about accepting or refusing a rule
_ADDED_EVENT = "added_event_id"  # its entry about the owner's own word
_STATE_BEFORE = "state_before"  # of a rejection that was allowed again
_TAKEN_OFF = "taken_off"  # added by AI, and taken off with "Undo"

_ACCEPTED_STATES = (SuggestionState.ACCEPTED, SuggestionState.CHANGED)


def get_suggestion(session: Session, suggestion_id: UUID) -> Suggestion:
    row = session.get(Suggestion, suggestion_id, populate_existing=True)

    if row is None:
        raise NotFoundError("This suggestion does not exist.")

    return row


def lock_suggestions(session: Session, suggestion_ids: Sequence[UUID]) -> None:
    """Their models, all at once, and brings them in step with the library."""
    model_ids = set(
        session.scalars(select(Suggestion.model_id).where(Suggestion.id.in_(suggestion_ids)))
    )
    tag_closing.lock_models(session, model_ids)
    tag_closing.keep_in_step(session, model_ids)


def changed_since(
    row: Suggestion, facts: ModelFacts, rows: Sequence[Suggestion]
) -> ChangedSince | None:
    """What changed first since this suggestion was made. ``rows`` are all of its model."""
    present = new_proposals.present_fingerprint(facts, rows)

    return next(
        (
            one
            for one in ChangedSince
            if one in row.fingerprint and row.fingerprint[one] != present[one]
        ),
        None,
    )


def decide_suggestion(
    session: Session,
    actor: Actor,
    suggestion_id: UUID,
    decision: SuggestionDecision,
    word: str | None = None,
) -> Suggestion:
    """One decision of the owner. The caller called ``lock_suggestions``.

    The same decision again changes nothing. Another one than what was decided before is refused:
    the first one counts, also from another device.
    """
    row = get_suggestion(session, suggestion_id)

    if decision is SuggestionDecision.UNDO:
        _undo_decision(session, actor, row)
    elif not _is_repeated(row, decision, word):
        row = _still_open(session, row)

        match decision:
            case SuggestionDecision.DROP:
                tag_closing.take_back(session, row, SuggestionState.DROPPED)
            case SuggestionDecision.REJECT:
                _reject(session, actor, row)
            case _:
                row = _take_over(session, actor, row, word)

    session.flush()

    return row


def _is_repeated(row: Suggestion, decision: SuggestionDecision, word: str | None) -> bool:
    match decision:
        case SuggestionDecision.ACCEPT:
            return row.state == SuggestionState.ACCEPTED
        case SuggestionDecision.REJECT:
            return row.state == SuggestionState.REJECTED
        case SuggestionDecision.DROP:
            return row.state == SuggestionState.DROPPED
        case _:
            # Changing only the capitals is accepting it.
            saved = row.changed_to if row.state == SuggestionState.CHANGED else row.tag

            return row.state in _ACCEPTED_STATES and saved is not None and saved == _tidy(word)


def _tidy(word: str | None) -> str:
    return " ".join((word or "").split())


def _still_open(session: Session, row: Suggestion) -> Suggestion:
    """The suggestion that this decision is about: a newer run may have made the same one again."""
    if row.state == SuggestionState.REPLACED:
        newer = session.scalar(
            select(Suggestion).where(
                Suggestion.model_id == row.model_id,
                Suggestion.normalised == row.normalised,
                Suggestion.state == SuggestionState.OPEN,
            )
        )

        if newer is not None:
            return newer

    if row.state in _ACCEPTED_STATES:
        raise ConflictError("This was already accepted.", code="already_accepted")

    if row.state == SuggestionState.REJECTED:
        raise ConflictError("This was already rejected.", code="already_rejected")

    if row.state != SuggestionState.OPEN:
        raise _suggestion_changed()

    return row


def _suggestion_changed() -> ConflictError:
    return ConflictError(
        "This suggestion was replaced by a newer one. Nothing was saved.", code="suggestion_changed"
    )


def _take_over(session: Session, actor: Actor, row: Suggestion, word: str | None) -> Suggestion:
    """Accept, or Change when ``word`` is another tag than the suggested one."""
    facts = library_port.model_facts(session, [row.model_id]).get(row.model_id)

    if facts is None:
        raise NotFoundError("This model isn't in the library any more.")

    if facts.own_tags_only:
        raise ConflictError("You keep only your own tags on this model.", code="own_tags_only")

    if row.maker == SuggestionMaker.RULE:
        # Rules are worked out again at once, so they are never out of date.
        rows = new_proposals.suggestions_of(session, [row.model_id])[row.model_id]
        fingerprint = new_proposals.present_fingerprint(facts, rows)
        new_proposals.suggest_by_rules(session, facts, fingerprint)
        row = _still_open(session, row)

    rows = new_proposals.suggestions_of(session, [row.model_id])[row.model_id]
    changed = changed_since(row, facts, rows)

    if changed is not None:
        refusal = _changed_since_suggested()
        refusal.context = {"changed_since": changed}
        raise refusal

    chosen = _tidy(word) or row.tag

    if library.is_same_tag(chosen, row.tag):
        _accept(session, actor, row, facts, chosen)
    else:
        _change(session, actor, row, facts, chosen)

    return row


def _written_on(facts: ModelFacts, tag: str) -> str | None:
    key = normalise(ProposalKind.TAG, tag)

    return next((one for one in facts.tags if normalise(ProposalKind.TAG, one) == key), None)


def _library_id_of(row: Suggestion) -> UUID:
    assert row.library_proposal_id is not None  # noqa: S101 - ``register`` gives it one

    return row.library_proposal_id


def _accept(session: Session, actor: Actor, row: Suggestion, facts: ModelFacts, tag: str) -> None:
    existing = _written_on(facts, tag)
    is_rule = row.maker == SuggestionMaker.RULE
    tag_closing.register(session, row)
    row.state = SuggestionState.ACCEPTED
    row.existing_tag = existing
    row.decided_at = utc_now()

    if existing is not None and not is_rule:
        # Only closed: nothing is added, and it never counts as rejected.
        library.close_suggestion(session, _library_id_of(row))
        session.flush()
        with_run = proposal_history.ai_tag(session, row)

        with correlation(with_run.correlation_id):
            proposal_history.tag_was_there(session, actor, with_run, tag, is_edited=False)

        return

    # For a rule the library writes the history, also when the model had the tag already.
    event_id = library.decide_tag(session, actor, _library_id_of(row), accept=True, spelling=tag)
    tag_closing.note(row, **{_LIBRARY_EVENT: str(event_id) if event_id else None})
    session.flush()

    if existing is not None:
        return

    _require_added(session, row)

    if not is_rule:
        with_run = proposal_history.ai_tag(session, row)

        with correlation(with_run.correlation_id):
            proposal_history.tag_accepted(session, actor, with_run, tag)


def _require_added(session: Session, row: Suggestion) -> None:
    library_id = _library_id_of(row)
    decided = library_port.decided_tags(session, [library_id]).get(library_id)

    if decided is None or decided.outcome is not SuggestionOutcome.ACCEPTED:
        raise ConflictError("The library did not add this tag.", code="tag_not_added")


def _reject(session: Session, actor: Actor, row: Suggestion) -> None:
    event_id = _refuse_in_library(session, actor, row)
    row.state = SuggestionState.REJECTED
    row.decided_at = utc_now()
    tag_closing.note(row, **{_LIBRARY_EVENT: str(event_id) if event_id else None})
    session.flush()

    if row.maker == SuggestionMaker.AI:
        with_run = proposal_history.ai_tag(session, row)

        with correlation(with_run.correlation_id):
            proposal_history.rejected(session, actor, with_run)


def _refuse_in_library(session: Session, actor: Actor, row: Suggestion) -> UUID | None:
    try:
        return library.decide_tag(session, actor, _library_id_of(row), accept=False)
    except NotFoundError:
        # It never got there: the owner kept only his own tags. This module remembers it.
        return None


def _change(session: Session, actor: Actor, row: Suggestion, facts: ModelFacts, word: str) -> None:
    """The owner's word becomes a tag of his own, and the suggested one doesn't come back.

    The history has two entries: the rejection, and the tag he added.
    """
    existing = _written_on(facts, word)
    _reject(session, actor, row)
    added_id = None

    if existing is None:
        added_id = library.add_tag(session, actor, row.model_id, word)

    row.state = SuggestionState.CHANGED
    row.changed_to = word
    row.existing_tag = existing
    tag_closing.note(row, **{_ADDED_EVENT: str(added_id) if added_id else None})
    session.flush()


# ── Taking a decision back ──────────────────────────────────────────────────────────────────────
def _undo_decision(session: Session, actor: Actor, row: Suggestion) -> None:
    if row.state == SuggestionState.OPEN:
        return

    if row.state == SuggestionState.DROPPED:
        _undo_allowing(session, row)
        return

    if row.state == SuggestionState.REPLACED:
        raise _suggestion_changed()

    if row.is_automatic:
        if row.state == SuggestionState.ACCEPTED:
            undo_added_tags(session, actor, [row.id])
        else:
            put_back_added_tags(session, actor, [row.id])

        return

    if row.state == SuggestionState.ACCEPTED:
        _undo_acceptance(session, actor, row)
    elif row.state == SuggestionState.CHANGED:
        _undo_change(session, actor, row)
    else:
        _undo_rejection(session, actor, row)


def _undo_allowing(session: Session, row: Suggestion) -> None:
    before = tag_closing.notes_of(row).get(_STATE_BEFORE)

    if before is None:
        raise _not_undoable("A dropped suggestion can be suggested again.")

    newer = session.scalar(
        select(Suggestion.id).where(
            Suggestion.model_id == row.model_id,
            Suggestion.normalised == row.normalised,
            Suggestion.created_at > row.created_at,
        )
    )

    if newer is not None:
        raise _suggestion_changed()

    row.state = before
    tag_closing.note(row, **{_STATE_BEFORE: None, tag_closing.ALLOWED: None})


def _not_undoable(detail: str) -> ConflictError:
    return ConflictError(detail, code="not_undoable")


def _renamed_since() -> ConflictError:
    return _not_undoable("You renamed this tag since. Change it on the model.")


def _undo_acceptance(session: Session, actor: Actor, row: Suggestion) -> None:
    if row.existing_tag is not None:
        raise _not_undoable("This suggestion added nothing. Change the tag on the model.")

    if _undo_in_library(session, actor, row, _LIBRARY_EVENT):
        _wait_as_before(session, row)
        return

    before = library.model_context(session, row.model_id)
    library_id = _library_id_of(row)
    label = library_port.decided_tags(session, [library_id])[library_id].label

    if not library.is_same_tag(label, row.tag):
        raise _renamed_since()

    if not library.is_as_accepted(session, library_id):
        raise _not_undoable("This tag was changed since it was accepted.")

    library.decide_tag(session, actor, library_id, accept=False)

    if label in library.model_context(session, row.model_id).tags:
        raise ConflictError(
            "The library kept the tag. Remove it on the model.", code="tag_not_removed"
        )

    if row.maker == SuggestionMaker.AI:
        with_run = proposal_history.ai_tag(session, row)

        with correlation(with_run.correlation_id):
            proposal_history.tag_undone(
                session,
                actor,
                with_run,
                label,
                before=before.tags,
                was_as_accepted=True,
            )

    tag_closing.reopen(session, row)


def _undo_change(session: Session, actor: Actor, row: Suggestion) -> None:
    _undo_in_library(session, actor, row, _ADDED_EVENT)
    _undo_rejection(session, actor, row)


def _undo_rejection(session: Session, actor: Actor, row: Suggestion) -> None:
    if tag_closing.notes_of(row).get(tag_closing.REMOVED_BY_HAND):
        raise _not_undoable("You removed this tag on the model. Allow it again instead.")

    if _undo_in_library(session, actor, row, _LIBRARY_EVENT):
        _wait_as_before(session, row)
        return

    tag_closing.reopen(session, row)
    proposal_history.allowed_again(session, actor, row)


def _undo_in_library(session: Session, actor: Actor, row: Suggestion, name: str) -> bool:
    """Takes back an entry that the library wrote, or raises its refusal. False: there is none."""
    event_id = tag_closing.notes_of(row).get(name)

    if event_id is None:
        return False

    library.undo(session, actor, UUID(event_id))
    tag_closing.note(row, **{name: None})

    return True


def _wait_as_before(session: Session, row: Suggestion) -> None:
    """The library already has it as suggested again."""
    row.state = SuggestionState.OPEN
    row.decided_at = None
    row.changed_to = None
    row.existing_tag = None
    session.flush()


def allow_again(session: Session, actor: Actor, suggestion_ids: Sequence[UUID]) -> int:
    """These tags may be suggested again. Returns how many were rejected until now."""
    lock_suggestions(session, suggestion_ids)
    allowed = 0

    for suggestion_id in dict.fromkeys(suggestion_ids):
        row = get_suggestion(session, suggestion_id)

        if row.state not in (SuggestionState.REJECTED, SuggestionState.CHANGED):
            continue

        tag_closing.note(row, **{_STATE_BEFORE: row.state, tag_closing.ALLOWED: True})
        row.state = SuggestionState.DROPPED
        session.flush()
        proposal_history.allowed_again(session, actor, row)
        allowed += 1

    return allowed


# ── Tags that AI added by itself ────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class AddedTagsChange:
    changed: int
    # Of the history, in the order of the tags.
    event_ids: list[UUID]


def add_by_itself(session: Session, run: Run, row: Suggestion) -> bool:
    """Accepts a new AI tag without asking. False: the library didn't take it, so it waits."""
    actor = Actor(ActorType.AI, run.model_name or run.provider_kind)
    library_id = _library_id_of(row)
    library.decide_tag(session, actor, library_id, accept=True)
    decided = library_port.decided_tags(session, [library_id]).get(library_id)

    if decided is None or decided.outcome is not SuggestionOutcome.ACCEPTED:
        return False

    row.state = SuggestionState.ACCEPTED
    row.is_automatic = True
    row.decided_at = utc_now()
    session.flush()

    with correlation(run.correlation_id):
        with_run = proposal_history.ai_tag(session, row)
        proposal_history.tag_accepted(session, actor, with_run, row.tag)

    return True


def undo_added_tags(
    session: Session, actor: Actor, suggestion_ids: Sequence[UUID]
) -> AddedTagsChange:
    """Off the model and rejected. One that isn't "Added by AI" any more is left alone."""
    changed = []

    for row in _added(session, suggestion_ids, SuggestionState.ACCEPTED):
        before = library.model_context(session, row.model_id).tags
        library_id = _library_id_of(row)
        label = library_port.decided_tags(session, [library_id])[library_id].label
        library.decide_tag(session, actor, library_id, accept=False)
        after = library.model_context(session, row.model_id).tags

        if label in after:
            raise ConflictError(
                "The library kept the tag. Remove it on the model.", code="tag_not_removed"
            )

        row.state = SuggestionState.REJECTED
        row.decided_at = utc_now()
        tag_closing.note(row, **{_TAKEN_OFF: True})
        session.flush()
        with_run = proposal_history.ai_tag(session, row)
        changed.append(proposal_history.TagOnModel(with_run, label, before, after))

    return _recorded(session, actor, changed, is_back=False)


def put_back_added_tags(
    session: Session, actor: Actor, suggestion_ids: Sequence[UUID]
) -> AddedTagsChange:
    """Undo of ``undo_added_tags``: on the model again, still "Added by AI", and not rejected.

    ASSUMPTION(put-back-origin): the library can only take it as accepted by the owner. That it is
    "Added by AI" stands in ``Suggestion.is_automatic``, which the pages read.
    """
    changed = []

    for row in _added(session, suggestion_ids, SuggestionState.REJECTED):
        if not tag_closing.notes_of(row).get(_TAKEN_OFF):
            continue

        before = library.model_context(session, row.model_id).tags
        key = row.normalised

        if any(normalise(ProposalKind.TAG, tag) == key for tag in before):
            raise ConflictError("The model has this tag again.", code="tag_already_there")

        row.library_proposal_id = new_id()
        tag_closing.register(session, row)
        library.decide_tag(session, actor, row.library_proposal_id, accept=True)
        _require_added(session, row)
        row.state = SuggestionState.ACCEPTED
        row.decided_at = utc_now()
        tag_closing.note(row, **{_TAKEN_OFF: None})
        session.flush()
        after = library.model_context(session, row.model_id).tags
        with_run = proposal_history.ai_tag(session, row)
        changed.append(proposal_history.TagOnModel(with_run, row.tag, before, after))

    return _recorded(session, actor, changed, is_back=True)


def _recorded(
    session: Session,
    actor: Actor,
    changed: Sequence[proposal_history.TagOnModel],
    *,
    is_back: bool,
) -> AddedTagsChange:
    if not changed:
        return AddedTagsChange(0, [])

    event_id = proposal_history.added_tags_changed(session, actor, changed, is_back=is_back)

    return AddedTagsChange(len(changed), [event_id] if event_id else [])


def keep_added_tags(
    session: Session, actor: Actor, suggestion_ids: Sequence[UUID]
) -> AddedTagsChange:
    """ "Keep as mine". Undoing that in the library makes it "Added by AI" again."""
    event_ids = []
    kept = 0

    for row in _added(session, suggestion_ids, SuggestionState.ACCEPTED):
        library_id = _library_id_of(row)
        label = library_port.decided_tags(session, [library_id])[library_id].label
        event_id = library.keep_tag(session, actor, row.model_id, label)
        row.is_kept = True
        kept += 1

        if event_id is not None:
            event_ids.append(event_id)

    session.flush()

    return AddedTagsChange(kept, event_ids)


def _added(
    session: Session, suggestion_ids: Sequence[UUID], state: SuggestionState
) -> list[Suggestion]:
    lock_suggestions(session, suggestion_ids)
    rows = [get_suggestion(session, one) for one in dict.fromkeys(suggestion_ids)]

    return [row for row in rows if row.is_automatic and not row.is_kept and row.state == state]


# For ``core.undo.UndoRegistry``: the entries about tags that AI added by itself.
UNDOABLE_ACTIONS = proposal_history.ABOUT_ADDED_TAGS


def preview_undo(session: Session, event_id: UUID) -> UndoEffect:
    """The undo itself, taken back, so it can't say something else than the undo."""
    savepoint = session.begin_nested()

    try:
        effect = undo_entry(session, OWNER, event_id)
    finally:
        savepoint.rollback()

    return UndoEffect(None, effect.changes)


def undo_entry(session: Session, actor: Actor, event_id: UUID) -> UndoEffect:
    """Takes these tags off again, or puts them back."""
    entry = activity.require_undoable(session, event_id)
    ids = proposal_history.ids_in(entry)
    lock_suggestions(session, ids)
    rows = list(session.scalars(select(Suggestion).where(Suggestion.id.in_(ids))))
    is_on_models = {row.state == SuggestionState.ACCEPTED for row in rows}

    if not rows and entry.action == "ai.proposal_accepted" and len(ids) == 1:
        return _undo_older_entry(session, actor, ids[0])

    if len(rows) != len(ids) or len(is_on_models) != 1:
        raise _changed_in_history()

    is_on = is_on_models.pop()
    change = undo_added_tags if is_on else put_back_added_tags
    done = change(session, actor, ids)

    if done.changed != len(ids) or len(done.event_ids) != 1:
        raise _changed_in_history()

    (undone_id,) = done.event_ids

    return UndoEffect(undone_id, activity.get_event(session, undone_id).changes)


def _undo_older_entry(session: Session, actor: Actor, proposal_id: UUID) -> UndoEffect:
    """A tag of the older routes, which has a ``Proposal`` and can't be put back."""
    proposal = session.get(Proposal, proposal_id)

    if proposal is None or proposal.status != ProposalStatus.ACCEPTED:
        raise _changed_in_history()

    undo(session, actor, proposal_id)
    undone = proposal_history.entry_of_undo(session, proposal)

    # He took the tag off himself before, which has an entry of its own.
    if undone is None:
        raise _changed_in_history()

    return UndoEffect(undone.id, undone.changes)


def _changed_in_history() -> ConflictError:
    return ConflictError(
        "This can't be undone any more.",
        code="cannot_be_undone",
        context={"reason": CHANGED_SINCE, "by_event_id": None},
    )
