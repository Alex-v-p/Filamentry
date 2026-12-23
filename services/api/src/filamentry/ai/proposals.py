"""Suggestions waiting for the owner, and what he decided about them.

A suggestion stores the value it was based on, so a later owner edit is never overwritten. A value
he rejected or undid is not suggested again.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, ActivityOutcome, Actor
from filamentry.ai import library_port
from filamentry.ai.answers import LibraryFilter, PlateFilter
from filamentry.ai.contracts import ProposalKind, ProposalStatus, ProviderKind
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


def has_tag(context: ModelContext, tag: str) -> bool:
    wanted = normalise(ProposalKind.TAG, tag)

    return any(normalise(ProposalKind.TAG, existing) == wanted for existing in context.tags)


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


def record(
    session: Session,
    proposal: Proposal,
    actor: Actor,
    verb: str,
    changes: dict[str, Any] | None = None,
) -> None:
    outcomes = {"proposed": ActivityOutcome.PROPOSED, "rejected": ActivityOutcome.REJECTED}
    shown = next(iter((proposal.accepted_value or proposal.value).values()), None)

    # A search filter holds the owner's own words, which the history does not need.
    if proposal.kind == ProposalKind.SEARCH_FILTER:
        shown = None

    label = proposal.kind.replace("_", " ")
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=f"ai.proposal_{verb}",
            target_type="model" if proposal.model_id else "ai_proposal",
            target_id=proposal.model_id or proposal.id,
            target_label=proposal.model_name,
            summary=f"AI {label} {verb}" + (f": “{str(shown)[:60]}”" if shown else ""),
            outcome=outcomes.get(verb, ActivityOutcome.SUCCEEDED),
            changes=changes or {},
            ai={
                "capability": proposal.kind,
                "model": proposal.model_version,
                "sample": proposal.sample,
                "automatic": proposal.automatic,
                "proposal_id": str(proposal.id),
                "run_id": str(proposal.run_id),
            },
            dedupe_key=f"ai.proposal_{verb}:{proposal.id}",
        ),
    )


def get(session: Session, proposal_id: UUID, *, lock: bool = False) -> Proposal:
    proposal = session.get(Proposal, proposal_id, with_for_update=lock, populate_existing=lock)

    if proposal is None:
        raise NotFoundError("This suggestion does not exist.")

    return proposal


def close_decided_tags(session: Session, model_id: UUID | None = None) -> None:
    """Closes waiting tag suggestions once the owner decided that tag in the library.

    The library never calls this module, so this looks there before suggestions are shown.
    """
    waiting = select(Proposal).where(
        Proposal.kind == ProposalKind.TAG, Proposal.status == ProposalStatus.PENDING
    )

    if model_id is not None:
        waiting = waiting.where(Proposal.model_id == model_id)

    # One that is being decided right now is left to that decision.
    by_library_id = {
        proposal.library_proposal_id: proposal
        for proposal in session.scalars(
            waiting.order_by(Proposal.id).with_for_update(skip_locked=True)
        )
        if proposal.library_proposal_id is not None
    }

    for library_id in library_port.decided_tags(session, list(by_library_id)):
        _supersede(by_library_id[library_id])

    session.flush()


def _supersede(proposal: Proposal) -> None:
    proposal.status = ProposalStatus.SUPERSEDED
    proposal.decided_at = utc_now()


def list_proposals(
    session: Session,
    *,
    status: ProposalStatus | None,
    kind: ProposalKind | None,
    model_id: UUID | None,
    limit: int,
    offset: int,
) -> tuple[list[Proposal], int]:
    close_decided_tags(session, model_id)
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


def _is_overtaken(session: Session, actor: Actor, proposal: Proposal, value: Any) -> bool:
    """Whether the owner put the suggested tag on the model himself. Then it closes."""
    if proposal.kind != ProposalKind.TAG or proposal.model_id is None:
        return False

    if proposal.status not in (ProposalStatus.PENDING, ProposalStatus.SUPERSEDED):
        return False

    is_edited = normalise(ProposalKind.TAG, value) != proposal.normalised

    if is_edited or not has_tag(library.model_context(session, proposal.model_id), value):
        return False

    if proposal.status == ProposalStatus.PENDING:
        # Still open there when the library sees two tags, such as "wall mount" and "wallmount".
        _reject_tag(session, actor, proposal)
        _supersede(proposal)
        session.flush()

    return True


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

    A tag suggestion that the owner overtook himself just closes, whichever answer he gives.
    """
    proposal = get(session, proposal_id, lock=True)
    wanted = ProposalStatus.ACCEPTED if accept else ProposalStatus.REJECTED
    kind = ProposalKind(proposal.kind)
    chosen = _chosen_value(proposal, value if accept else None)

    if proposal.status == wanted:
        accepted = next(iter((proposal.accepted_value or {}).values()), None)

        if not accept or value is None or accepted == chosen:
            return proposal

    # There is nothing left to turn down.
    if not accept and proposal.status in (ProposalStatus.SUPERSEDED, ProposalStatus.UNDONE):
        return proposal

    if accept and _is_overtaken(session, actor, proposal, chosen):
        return proposal

    if proposal.status != ProposalStatus.PENDING:
        raise ConflictError("This suggestion was already decided.", code="already_decided")

    with correlation(proposal.correlation_id):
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

        changes = None

        if accept and kind is not ProposalKind.SEARCH_FILTER:
            field = "tags" if kind is ProposalKind.TAG else str(kind)
            before = None if kind is ProposalKind.TAG else proposal.based_on["text"]
            changes = {field: {"from": before, "to": chosen}}

        record(session, proposal, actor, str(wanted), changes)

    return proposal


def undo(session: Session, actor: Actor, proposal_id: UUID) -> Proposal:
    """Takes back a tag that was accepted, by hand or automatically."""
    proposal = get(session, proposal_id, lock=True)

    if proposal.status == ProposalStatus.UNDONE:
        return proposal

    if proposal.status != ProposalStatus.ACCEPTED or proposal.kind != ProposalKind.TAG:
        raise ConflictError("Only an accepted tag can be undone here.", code="not_undoable")

    tag = proposal.accepted_value["tag"] if proposal.accepted_value else proposal.value["tag"]

    with correlation(proposal.correlation_id):
        # ASSUMPTION(library-undo): rejecting an accepted suggestion removes the tag it added.
        library.decide_tag(session, actor, _library_id(proposal), accept=False)

        if proposal.model_id and has_tag(library.model_context(session, proposal.model_id), tag):
            raise ConflictError(
                "The library kept the tag. Remove it on the model.", code="tag_not_removed"
            )

        proposal.status = ProposalStatus.UNDONE
        proposal.decided_at = utc_now()
        session.flush()
        record(session, proposal, actor, "undone", {"tags": {"from": tag, "to": None}})

    return proposal
