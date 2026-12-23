"""Storing what the AI came up with as suggestions that wait for the owner.

What he already decided, or already has, is not suggested again.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor, ActorType
from filamentry.ai.contracts import ProposalKind, ProposalStatus
from filamentry.ai.models import Proposal, Run
from filamentry.ai.proposals import (
    current_value,
    has_tag,
    normalise,
    record,
    tag_suggestion,
)
from filamentry.core.clock import utc_now
from filamentry.core.ids import new_id
from filamentry.library import service as library
from filamentry.library.contracts import ModelContext


def _already_decided(session: Session, model_id: UUID, kind: ProposalKind, key: str) -> bool:
    query = select(Proposal.id).where(
        Proposal.model_id == model_id, Proposal.kind == kind, Proposal.normalised == key
    )

    # A text that only made way for a newer one may be suggested again. A tag that was overtaken
    # is the owner's own: once he removes it, no other spelling of it may come back.
    if kind is not ProposalKind.TAG:
        query = query.where(Proposal.status != ProposalStatus.SUPERSEDED)

    return session.execute(query.limit(1)).scalar_one_or_none() is not None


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
        based_on = current_value(session, kind, context)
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
        is_open = library.suggest_tag(
            session,
            tag_suggestion(run.provider_kind, context.model_id, text, evidence, proposal_id),
        )

        # The owner refused or removed this tag on the model itself: nothing may wait for him.
        if not is_open:
            session.execute(delete(Proposal).where(Proposal.id == proposal_id))

            return None

    proposal = session.get_one(Proposal, proposal_id)
    record(session, proposal, Actor(ActorType.AI, run.model_name or run.provider_kind), "proposed")

    return proposal
