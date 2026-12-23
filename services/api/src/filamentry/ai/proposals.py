"""Suggestions waiting for the owner, and what he decided about them.

A suggestion stores the value it was based on, so a later owner edit is never overwritten. A value
he rejected or undid is not suggested again.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, ActivityOutcome, Actor, ActorType
from filamentry.ai import library_port
from filamentry.ai.answers import LibraryFilter, PlateFilter
from filamentry.ai.contracts import ProposalKind, ProposalStatus, ProviderKind
from filamentry.ai.models import Proposal, Run
from filamentry.core.clock import utc_now
from filamentry.core.correlation import correlation
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.core.ids import new_id
from filamentry.library import service as library
from filamentry.library.contracts import ModelContext, SuggestionOrigin, TagSuggestion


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


def _current_value(session: Session, kind: ProposalKind, context: ModelContext) -> dict[str, Any]:
    if kind is ProposalKind.DESCRIPTION:
        return {"text": context.description}

    summary = accepted_summary(session, context.model_id)

    return {"text": summary.accepted_value["text"] if summary and summary.accepted_value else None}


def _already_decided(session: Session, model_id: UUID, kind: ProposalKind, key: str) -> bool:
    return (
        session.execute(
            select(Proposal.id)
            .where(
                Proposal.model_id == model_id,
                Proposal.kind == kind,
                Proposal.normalised == key,
                Proposal.status != ProposalStatus.SUPERSEDED,
            )
            .limit(1)
        ).scalar_one_or_none()
        is not None
    )


def propose(
    session: Session,
    run: Run,
    context: ModelContext,
    kind: ProposalKind,
    text: str,
    evidence: dict[str, Any],
) -> Proposal | None:
    """Stores one suggestion, or None when there is nothing new to decide."""
    text = text.strip()
    key = normalise(kind, text)

    if not text or _already_decided(session, context.model_id, kind, key):
        return None

    if kind is ProposalKind.TAG:
        if has_tag(context, text):
            return None

        based_on: dict[str, Any] = {"present": False}
        value = {"tag": text}
    else:
        based_on = _current_value(session, kind, context)
        value = {"text": text}

        if based_on["text"] == text:
            return None

        # Only the newest text waits; an older pending one would be a stale choice.
        for older in session.execute(
            select(Proposal).where(
                Proposal.model_id == context.model_id,
                Proposal.kind == kind,
                Proposal.status == ProposalStatus.PENDING,
            )
        ).scalars():
            older.status = ProposalStatus.SUPERSEDED

        session.flush()

    proposal_id = new_id()
    created = session.execute(
        insert(Proposal)
        .values(
            id=proposal_id,
            run_id=run.id,
            kind=kind,
            model_id=context.model_id,
            model_name=context.name,
            value=value,
            normalised=key,
            based_on=based_on,
            evidence=evidence,
            provider_kind=run.provider_kind,
            model_version=run.model_name,
            sample=run.sample,
            status=ProposalStatus.PENDING,
            automatic=False,
            library_proposal_id=proposal_id if kind is ProposalKind.TAG else None,
            correlation_id=run.correlation_id,
            version=1,
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        .on_conflict_do_nothing()
        .returning(Proposal.id)
    ).scalar_one_or_none()

    if created is None:
        return None

    if kind is ProposalKind.TAG:
        library.suggest_tag(
            session,
            _tag_suggestion(run.provider_kind, context.model_id, text, evidence, proposal_id),
        )

    proposal = session.get_one(Proposal, proposal_id)
    _record(session, proposal, Actor(ActorType.AI, run.model_name or run.provider_kind), "proposed")

    return proposal


def _tag_suggestion(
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


def _record(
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


def list_proposals(
    session: Session,
    *,
    status: ProposalStatus | None,
    kind: ProposalKind | None,
    model_id: UUID | None,
    limit: int,
    offset: int,
) -> tuple[list[Proposal], int]:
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


def _apply(session: Session, actor: Actor, proposal: Proposal, value: str) -> None:
    """Writes an accepted value through the module that owns it."""
    kind = ProposalKind(proposal.kind)

    if kind is ProposalKind.SEARCH_FILTER or proposal.model_id is None:
        return

    context = library.model_context(session, proposal.model_id)

    if kind is not ProposalKind.TAG:
        if _current_value(session, kind, context) != proposal.based_on:
            raise _changed_since_suggested()

        if kind is ProposalKind.DESCRIPTION:
            library_port.set_description(session, actor, proposal.model_id, value)

        # An accepted summary lives in this module: it is AI text, marked as such.
        return

    if has_tag(context, value):
        raise _changed_since_suggested()

    suggested = proposal.value["tag"]
    same_tag = normalise(kind, value) == normalise(kind, suggested)

    # The library offers no way to store another spelling of the same tag, so saying yes here
    # would record a correction that did not happen.
    if same_tag and value != suggested:
        raise InvalidInputError(
            "A change of only capitals or spacing cannot be applied here. Accept the tag as it "
            "is, then correct the spelling on the model.",
            code="tag_spelling_not_applied",
        )

    if not same_tag:
        # An edited tag: the suggested one is turned down and the owner's wording added.
        library.decide_tag(session, actor, _library_id(proposal), accept=False)
        proposal.library_proposal_id = new_id()
        library.suggest_tag(
            session,
            _tag_suggestion(
                proposal.provider_kind,
                proposal.model_id,
                value,
                proposal.evidence,
                proposal.library_proposal_id,
            ),
        )

    library.decide_tag(session, actor, _library_id(proposal), accept=True)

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
    """Accepts (optionally edited) or rejects. The same decision again changes nothing."""
    proposal = get(session, proposal_id, lock=True)
    wanted = ProposalStatus.ACCEPTED if accept else ProposalStatus.REJECTED
    kind = ProposalKind(proposal.kind)
    chosen = _chosen_value(proposal, value if accept else None)

    if proposal.status == wanted:
        accepted = next(iter((proposal.accepted_value or {}).values()), None)

        if not accept or value is None or accepted == chosen:
            return proposal

    if proposal.status != ProposalStatus.PENDING:
        raise ConflictError("This suggestion was already decided.", code="already_decided")

    with correlation(proposal.correlation_id):
        if accept:
            _apply(session, actor, proposal, chosen)
            (field,) = proposal.value
            proposal.accepted_value = {field: chosen}
        elif kind is ProposalKind.TAG:
            library.decide_tag(session, actor, _library_id(proposal), accept=False)

        proposal.status = wanted
        proposal.automatic = automatic
        proposal.decided_at = utc_now()
        session.flush()

        changes = None

        if accept and kind is not ProposalKind.SEARCH_FILTER:
            field = "tags" if kind is ProposalKind.TAG else str(kind)
            before = None if kind is ProposalKind.TAG else proposal.based_on["text"]
            changes = {field: {"from": before, "to": chosen}}

        _record(session, proposal, actor, str(wanted), changes)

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
        _record(session, proposal, actor, "undone", {"tags": {"from": tag, "to": None}})

    return proposal
