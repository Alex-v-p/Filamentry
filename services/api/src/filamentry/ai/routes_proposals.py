"""Suggestions and the owner's decisions on them."""

from uuid import UUID

from fastapi import APIRouter
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.ai import proposals
from filamentry.ai.contracts import ProposalKind, ProposalStatus
from filamentry.ai.models import Proposal
from filamentry.ai.schemas import (
    AcceptRequest,
    Decision,
    DecisionResult,
    DecisionResults,
    DecisionsRequest,
    ProposalOut,
    SummaryOut,
)
from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep
from filamentry.core.errors import DomainError
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.core.pagination import Limit, Offset, Page

router = APIRouter()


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
    proposal = proposals.accepted_summary(session, model_id)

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
