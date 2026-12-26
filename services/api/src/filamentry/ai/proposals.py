"""Suggestions waiting for the owner, and what he decided about them.

A suggestion stores the value it was based on, so a later owner edit is never overwritten. A value
he rejected or undid is not suggested again.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.ai import library_port, proposal_history, tag_closing
from filamentry.ai.answers import LibraryFilter, PlateFilter
from filamentry.ai.contracts import ProposalKind, ProposalStatus, ProviderKind
from filamentry.ai.history_text import already_has
from filamentry.ai.models import Proposal
from filamentry.core.clock import utc_now
from filamentry.core.correlation import correlation
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.core.ids import new_id
from filamentry.library import service as library
from filamentry.library.contracts import ModelContext, SuggestionOrigin, TagSuggestion

# As long as the library's own tags may be.
MAX_TAG_LENGTH = 300


def normalise(kind: ProposalKind, text: str) -> str:
    """ "25 mm" and "25mm" are the same tag; other text only ignores case and spacing."""
    separator = "" if kind is ProposalKind.TAG else " "

    return separator.join(text.casefold().split())


def existing_tag(context: ModelContext, tag: str) -> str | None:
    """How this tag is written on the model, or None when it isn't there."""
    wanted = normalise(ProposalKind.TAG, tag)

    return next((one for one in context.tags if normalise(ProposalKind.TAG, one) == wanted), None)


def has_tag(context: ModelContext, tag: str) -> bool:
    return existing_tag(context, tag) is not None


def accepted_summary(session: Session, model_id: UUID) -> Proposal | None:
    return session.execute(
        select(Proposal)
        .where(
            Proposal.model_id == model_id,
            Proposal.kind == ProposalKind.SUMMARY,
            Proposal.status == ProposalStatus.ACCEPTED,
        )
        .order_by(Proposal.decided_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def current_value(session: Session, kind: ProposalKind, context: ModelContext) -> dict[str, Any]:
    if kind is ProposalKind.DESCRIPTION:
        return {"text": context.description}

    summary = accepted_summary(session, context.model_id)

    return {"text": summary.accepted_value["text"] if summary and summary.accepted_value else None}


def tag_suggestion(
    provider_kind: str, model_id: UUID, tag: str, evidence: dict[str, Any], proposal_id: UUID
) -> TagSuggestion:
    sample = provider_kind == ProviderKind.FAKE

    return TagSuggestion(
        origin=SuggestionOrigin.SAMPLE_AI if sample else SuggestionOrigin.AI,
        model_id=model_id,
        tag=tag,
        evidence=evidence,
        proposal_id=proposal_id,
    )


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
            session, actor, proposal.model_id, value, based_on=proposal.based_on["text"]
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
