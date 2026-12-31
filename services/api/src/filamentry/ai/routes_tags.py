"""Suggested tags and descriptions, and the owner's decisions on them."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.ai import descriptions, library_port, proposals, suggestions
from filamentry.ai.contracts import Feature, ProposalKind, ProposalStatus
from filamentry.ai.models import Proposal
from filamentry.ai.schemas import RunList, RunOut, RunRow
from filamentry.ai.schemas_tags import (
    AcceptRequest,
    AllowAgainRequest,
    AllowedAgain,
    AutomaticTagsChanged,
    AutomaticTagsRequest,
    Decision,
    DecisionResult,
    DecisionResults,
    DecisionsRequest,
    DescriptionDecision,
    ProposalOut,
    SuggestedDescription,
    SuggestedTags,
    SuggestionsOfModel,
    SuggestionView,
    SuggestRequest,
    SummaryOut,
    TagDecisionResults,
    TagDecisionsRequest,
    TagRunPreview,
    TagRunRequest,
    TagRunStarted,
)
from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep
from filamentry.core.errors import DomainError, InvalidInputError
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.core.pagination import Limit, Offset, Page

router = APIRouter()


@router.get("/tag-suggestions")
def list_tag_suggestions(
    session: SessionDep,
    show: SuggestionView = SuggestionView.REVIEW,
    limit: Limit = 20,
    offset: Offset = 0,
) -> SuggestedTags:
    """Per model, the newest suggestion first, in a model AI before rules."""
    return suggestions.page(session, show, limit=limit, offset=offset)


@router.post("/tag-suggestions/decide")
def decide_tag_suggestions(
    body: TagDecisionsRequest, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> TagDecisionResults:
    """Each is saved by itself, so some can fail."""
    return run_once(
        session,
        scope="ai.decide_tags",
        key=key,
        request=body,
        result_type=TagDecisionResults,
        operation=lambda: suggestions.decide_several(session, actor, body.decisions),
    )


@router.post("/tag-suggestions/allow-again")
def allow_tags_again(
    body: AllowAgainRequest, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> AllowedAgain:
    return run_once(
        session,
        scope="ai.allow_tags_again",
        key=key,
        request=body,
        result_type=AllowedAgain,
        operation=lambda: AllowedAgain(
            allowed=proposals.allow_again(session, actor, body.suggestion_ids)
        ),
    )


@router.get("/tag-runs/preview")
def preview_tag_run(
    session: SessionDep, model_ids: Annotated[list[UUID] | None, Query(max_length=100)] = None
) -> TagRunPreview:
    """How many models and how long, for the question before a run."""
    return suggestions.preview(session, model_ids)


@router.post("/tag-runs")
def suggest_tags(
    body: TagRunRequest, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> TagRunStarted:
    """One request is one run, whatever the number of models. Rules answer at once."""
    return run_once(
        session,
        scope="ai.tag_run",
        key=key,
        request=body,
        result_type=TagRunStarted,
        operation=lambda: suggestions.ask_for_tags(session, actor, body),
    )


def _tags_changed(done: proposals.AddedTagsChange) -> AutomaticTagsChanged:
    return AutomaticTagsChanged(
        changed=done.changed,
        event_id=done.event_ids[0] if len(done.event_ids) == 1 else None,
        event_ids=done.event_ids,
    )


@router.post("/automatic-tags/undo")
def undo_automatic_tags(
    body: AutomaticTagsRequest, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> AutomaticTagsChanged:
    return run_once(
        session,
        scope="ai.undo_automatic_tags",
        key=key,
        request=body,
        result_type=AutomaticTagsChanged,
        operation=lambda: _tags_changed(
            proposals.undo_added_tags(session, actor, body.suggestion_ids)
        ),
    )


@router.post("/automatic-tags/put-back")
def put_back_automatic_tags(
    body: AutomaticTagsRequest, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> AutomaticTagsChanged:
    return run_once(
        session,
        scope="ai.put_back_automatic_tags",
        key=key,
        request=body,
        result_type=AutomaticTagsChanged,
        operation=lambda: _tags_changed(
            proposals.put_back_added_tags(session, actor, body.suggestion_ids)
        ),
    )


@router.post("/automatic-tags/keep")
def keep_automatic_tags(
    body: AutomaticTagsRequest, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> AutomaticTagsChanged:
    return run_once(
        session,
        scope="ai.keep_automatic_tags",
        key=key,
        request=body,
        result_type=AutomaticTagsChanged,
        operation=lambda: _tags_changed(
            proposals.keep_added_tags(session, actor, body.suggestion_ids)
        ),
    )


# ── On a model page ─────────────────────────────────────────────────────────────────────────────
@router.get("/models/{model_id}/suggestions")
def get_suggestions_of_model(model_id: UUID, session: SessionDep) -> SuggestionsOfModel:
    return suggestions.of_model(session, model_id)


@router.post("/models/{model_id}/description")
def suggest_description(
    model_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> RunRow:
    return run_once(
        session,
        scope=f"ai.suggest_description:{model_id}",
        key=key,
        request={},
        result_type=RunRow,
        operation=lambda: descriptions.request(session, actor, model_id),
    )


@router.post("/descriptions/{suggestion_id}/decide")
def decide_description(
    suggestion_id: UUID,
    body: DescriptionDecision,
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
) -> SuggestedDescription:
    return run_once(
        session,
        scope=f"ai.decide_description:{suggestion_id}",
        key=key,
        request=body,
        result_type=SuggestedDescription,
        operation=lambda: descriptions.decide(session, actor, suggestion_id, body.decision),
    )


# ── The older routes, until the ones above take over ────────────────────────────────────────────
@router.post("/suggestions")
def request_suggestions(
    body: SuggestRequest, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> RunList:
    allowed = (Feature.TAGS, Feature.SUMMARIES)

    if any(feature not in allowed for feature in body.features):
        raise InvalidInputError("Suggestions are for tags and summaries.")

    def queue() -> RunList:
        queued = suggestions.request_for_models(session, body.model_ids, body.features, actor=actor)

        return RunList(runs=[RunOut.model_validate(run) for run in queued])

    return run_once(
        session, scope="ai.suggest", key=key, request=body, result_type=RunList, operation=queue
    )


def _answer(proposal: Proposal) -> ProposalOut:
    answer = ProposalOut.model_validate(proposal)

    return answer.model_copy(update={"message": proposals.message_about(proposal)})


@router.get("/proposals")
def list_proposals(
    session: SessionDep,
    status: ProposalStatus | None = None,
    kind: ProposalKind | None = None,
    model_id: UUID | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[ProposalOut]:
    rows, total = proposals.list_proposals(
        session, status=status, kind=kind, model_id=model_id, limit=limit, offset=offset
    )
    items = [_answer(row) for row in rows]

    return Page(items=items, total=total, limit=limit, offset=offset)


def _decided_once(
    session: Session,
    actor: Actor,
    proposal_id: UUID,
    key: str,
    accept: bool,
    body: AcceptRequest,
) -> ProposalOut:
    return run_once(
        session,
        scope=f"ai.decide:{proposal_id}",
        key=key,
        request={"accept": accept, "edit": body.model_dump(mode="json", exclude_defaults=True)},
        result_type=ProposalOut,
        operation=lambda: _answer(
            proposals.decide(session, actor, proposal_id, accept=accept, value=body.edited())
        ),
    )


@router.post("/proposals/{proposal_id}/accept")
def accept_proposal(
    proposal_id: UUID,
    body: AcceptRequest,
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
) -> ProposalOut:
    return _decided_once(session, actor, proposal_id, key, True, body)


@router.post("/proposals/{proposal_id}/reject")
def reject_proposal(
    proposal_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> ProposalOut:
    return _decided_once(session, actor, proposal_id, key, False, AcceptRequest())


@router.post("/proposals/{proposal_id}/undo")
def undo_proposal(
    proposal_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> ProposalOut:
    return run_once(
        session,
        scope=f"ai.undo:{proposal_id}",
        key=key,
        request={},
        result_type=ProposalOut,
        operation=lambda: _answer(proposals.undo(session, actor, proposal_id)),
    )


def _one_decision(session: Session, actor: Actor, decision: Decision) -> DecisionResult:
    try:
        # One refused suggestion must not undo the others.
        with session.begin_nested():
            proposal = proposals.decide(
                session,
                actor,
                decision.proposal_id,
                accept=decision.accept,
                value=decision.edited(),
            )
    except DomainError as error:
        return DecisionResult(
            proposal_id=decision.proposal_id,
            status=None,
            error_code=error.code,
            error=error.detail,
        )

    return DecisionResult(
        proposal_id=proposal.id,
        status=ProposalStatus(proposal.status),
        message=proposals.message_about(proposal),
    )


@router.post("/proposals/decisions")
def decide_proposals(
    body: DecisionsRequest, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> DecisionResults:
    return run_once(
        session,
        scope="ai.decide_many",
        key=key,
        request=body,
        result_type=DecisionResults,
        operation=lambda: DecisionResults(
            results=[_one_decision(session, actor, item) for item in body.decisions]
        ),
    )


@router.get("/models/{model_id}/summary")
def get_summary(model_id: UUID, session: SessionDep) -> SummaryOut:
    proposal = library_port.accepted_summary(session, model_id)

    if proposal is None or proposal.accepted_value is None:
        return SummaryOut(
            model_id=model_id,
            text=None,
            proposal_id=None,
            edited=False,
            sample=False,
            model_version=None,
        )

    return SummaryOut(
        model_id=model_id,
        text=proposal.accepted_value["text"],
        proposal_id=proposal.id,
        edited=proposal.accepted_value != proposal.value,
        sample=proposal.sample,
        model_version=proposal.model_version,
    )
