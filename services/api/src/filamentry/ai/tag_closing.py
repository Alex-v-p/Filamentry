"""Closes waiting tag suggestions once the owner decided that tag in the library itself.

The library never calls this module, so this looks there before suggestions are shown or decided.
The library already recorded his decision in the history; closing adds nothing to it.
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


def close_all_decided(session: Session, model_id: UUID | None = None) -> None:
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
