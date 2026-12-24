"""Keeps tag suggestions in step with what the owner decided in the library itself.

A waiting one closes once he decided that tag there, and opens again when he undoes that decision.
The library never calls this module, so this looks there before suggestions are shown or decided.
The library already recorded it in the history; this adds nothing to it.
"""

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.ai import library_port
from filamentry.ai.contracts import ProposalKind, ProposalStatus
from filamentry.ai.library_port import SuggestionOutcome
from filamentry.ai.models import Proposal
from filamentry.core.clock import utc_now

STATUS_AFTER = {
    SuggestionOutcome.ACCEPTED: ProposalStatus.ACCEPTED,
    SuggestionOutcome.REJECTED: ProposalStatus.REJECTED,
    SuggestionOutcome.OVERTAKEN: ProposalStatus.SUPERSEDED,
    SuggestionOutcome.ALREADY_THERE: ProposalStatus.ACCEPTED,
}


def _reopen(proposal: Proposal) -> None:
    proposal.status = ProposalStatus.PENDING
    proposal.decided_at = None
    proposal.accepted_value = None
    proposal.existing_tag = None


def reopen_if_undone(session: Session, proposal: Proposal) -> None:
    """``proposal`` is locked by the caller.

    The library only says that a suggestion waits when nothing decided it, or that was undone. A
    decision made in this module stays decided in the library, and one undone here has a status of
    its own, so both are left alone.
    """
    if proposal.kind != ProposalKind.TAG or proposal.status not in STATUS_AFTER.values():
        return

    if proposal.library_proposal_id in library_port.open_tags(session, proposal.model_id):
        _reopen(proposal)
        session.flush()


def _reopen_all_undone(session: Session, model_id: UUID | None) -> None:
    closed = select(Proposal).where(
        Proposal.kind == ProposalKind.TAG,
        Proposal.status.in_(set(STATUS_AFTER.values())),
        Proposal.library_proposal_id.in_(library_port.open_tags(session, model_id)),
    )

    for proposal in session.scalars(closed.order_by(Proposal.id).with_for_update(skip_locked=True)):
        _reopen(proposal)

    session.flush()


def close_all_decided(session: Session, model_id: UUID | None = None) -> None:
    """Brings every tag suggestion in step, in both directions."""
    _reopen_all_undone(session, model_id)

    waiting = select(Proposal).where(
        Proposal.kind == ProposalKind.TAG, Proposal.status == ProposalStatus.PENDING
    )

    if model_id is not None:
        waiting = waiting.where(Proposal.model_id == model_id)

    # One that is being decided right now is left to that decision.
    locked = session.scalars(waiting.order_by(Proposal.id).with_for_update(skip_locked=True))
    close_decided(session, locked)


def close_decided(session: Session, waiting: Iterable[Proposal]) -> None:
    """``waiting`` are pending tag suggestions that the caller has locked."""
    by_library_id = {
        proposal.library_proposal_id: proposal
        for proposal in waiting
        if proposal.library_proposal_id is not None
    }

    for library_id, decided in library_port.decided_tags(session, list(by_library_id)).items():
        proposal = by_library_id[library_id]
        proposal.status = STATUS_AFTER[decided.outcome]
        proposal.decided_at = utc_now()

        if decided.outcome is SuggestionOutcome.ACCEPTED:
            proposal.accepted_value = {"tag": decided.label}
        elif decided.outcome is SuggestionOutcome.ALREADY_THERE:
            proposal.accepted_value = proposal.value
            proposal.existing_tag = decided.label

    session.flush()
