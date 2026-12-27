"""Keeps tag suggestions in step with what the owner decided in the library itself.

A waiting one closes once he decided that tag there, and opens again when he undoes that decision.
The library never calls this module, so this looks there before suggestions are shown or decided.
The library already recorded it in the history; this adds nothing to it.
"""

from collections.abc import Collection, Iterable
from contextlib import suppress
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.ai import library_port
from filamentry.ai.contracts import (
    ProposalKind,
    ProposalStatus,
    SuggestionMaker,
    SuggestionState,
)
from filamentry.ai.library_port import DecidedSuggestion, SuggestionOutcome
from filamentry.ai.models import Proposal, Suggestion
from filamentry.core.clock import utc_now
from filamentry.core.errors import NotFoundError
from filamentry.core.ids import new_id
from filamentry.library import service as library
from filamentry.library.contracts import SuggestionOrigin, TagSuggestion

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


# ── Suggested tags (``Suggestion``) ─────────────────────────────────────────────────────────────
#
# Every change of the suggestions of a model holds ``lock_models`` first and the model itself, in
# the library, after that.

# In ``notes_of``. The library still refuses the tag, but the owner allowed it since.
ALLOWED = "allowed"
# He took the tag off the model himself, after it came there from a suggestion.
REMOVED_BY_HAND = "removed_by_hand"


def lock_models(session: Session, model_ids: Collection[UUID], *, wait: bool = True) -> set[UUID]:
    """Until the transaction ends. Without ``wait`` those that somebody else has are left out."""
    locked = set()

    for model_id in sorted(set(model_ids)):
        lock_id = func.hashtextextended(f"ai-tags:{model_id}", 0)

        if wait:
            session.execute(select(func.pg_advisory_xact_lock(lock_id)))
            locked.add(model_id)
        elif session.scalar(select(func.pg_try_advisory_xact_lock(lock_id))):
            locked.add(model_id)

    return locked


def notes_of(row: Suggestion) -> dict[str, Any]:
    notes: dict[str, Any] = row.reason.get("notes", {})

    return notes


def note(row: Suggestion, **notes: Any) -> None:
    """None takes a note away."""
    kept = {name: one for name, one in {**notes_of(row), **notes}.items() if one is not None}
    row.reason = {**row.reason, "notes": kept}


def register(session: Session, row: Suggestion) -> bool:
    """Tells the library about it. False: the owner decided this tag there, or he keeps only his
    own tags. Doing it again changes nothing."""
    if row.maker == SuggestionMaker.RULE:
        origin = SuggestionOrigin.RULE
    else:
        origin = SuggestionOrigin.SAMPLE_AI if row.sample else SuggestionOrigin.AI

    if row.library_proposal_id is None:
        row.library_proposal_id = new_id()

    return library.suggest_tag(
        session,
        TagSuggestion(
            origin=origin,
            model_id=row.model_id,
            tag=row.tag,
            evidence={"suggestion_id": str(row.id)},
            proposal_id=row.library_proposal_id,
        ),
    )


def reopen(session: Session, row: Suggestion) -> None:
    """It waits again. The library gets it as a new one, which the owner may accept there even
    after he refused that tag; the refusal itself stays there, hence ``ALLOWED``."""
    row.library_proposal_id = new_id()
    _wait_again(row)
    note(row, **{ALLOWED: not register(session, row) or None, REMOVED_BY_HAND: None})
    session.flush()


def _wait_again(row: Suggestion) -> None:
    row.state = SuggestionState.OPEN
    row.decided_at = None
    row.changed_to = None
    row.existing_tag = None
    row.is_automatic = False
    row.is_kept = False


def take_back(session: Session, row: Suggestion, state: SuggestionState) -> None:
    """It no longer waits and nobody decided about its tag."""
    row.state = state
    row.decided_at = utc_now()

    if row.library_proposal_id is not None:
        # Not registered when the owner kept only his own tags at that moment.
        with suppress(NotFoundError):
            library.close_suggestion(session, row.library_proposal_id)

    session.flush()


def keep_in_step(session: Session, model_ids: Collection[UUID]) -> None:
    """Follows what the owner did with these tags in the library: on the model page, in the list of
    tags, or by undoing it. The caller holds ``lock_models``."""
    rows = session.scalars(
        select(Suggestion)
        .where(
            Suggestion.model_id.in_(model_ids),
            Suggestion.state.in_(
                [SuggestionState.OPEN, SuggestionState.ACCEPTED, SuggestionState.REJECTED]
            ),
            Suggestion.existing_tag.is_(None),
            Suggestion.library_proposal_id.is_not(None),
        )
        .execution_options(populate_existing=True)
    ).all()

    if not rows:
        return

    library_ids = [row.library_proposal_id for row in rows if row.library_proposal_id]
    decided = library_port.decided_tags(session, library_ids)
    waiting = set(library_port.open_tags(session))
    # Only the mark "Added by AI" depends on the lock.
    models_with_mark = {
        row.model_id for row in rows if row.is_automatic and row.library_proposal_id in decided
    }
    locked = {
        library_id
        for model_id in models_with_mark
        for library_id in library_port.locked_tags(session, model_id)
    }

    for row in rows:
        if row.library_proposal_id is not None:
            library_id = row.library_proposal_id
            _follow(
                row,
                decided.get(library_id),
                is_waiting=library_id in waiting,
                is_locked=library_id in locked,
            )

    session.flush()


def _follow(
    row: Suggestion, decided: DecidedSuggestion | None, *, is_waiting: bool, is_locked: bool
) -> None:
    if decided is None:
        # He undid his decision in the library.
        if is_waiting and row.state != SuggestionState.OPEN:
            _wait_again(row)
            note(row, **{REMOVED_BY_HAND: None})

        return

    if decided.outcome is SuggestionOutcome.REJECTED:
        if row.state == SuggestionState.ACCEPTED:
            row.state = SuggestionState.REJECTED
            row.decided_at = utc_now()
            note(row, **{REMOVED_BY_HAND: True})
        elif row.state == SuggestionState.OPEN and not notes_of(row).get(ALLOWED):
            row.state = SuggestionState.REJECTED
            row.decided_at = utc_now()

        return

    if decided.outcome is SuggestionOutcome.ACCEPTED:
        if row.state != SuggestionState.ACCEPTED:
            row.state = SuggestionState.ACCEPTED
            row.decided_at = utc_now()
            note(row, **{REMOVED_BY_HAND: None})

        # Renamed, merged into another tag or locked: it is his own now. Undoing that ends it.
        row.is_kept = is_locked or not library.is_same_tag(decided.label, row.tag)
    elif row.state == SuggestionState.ACCEPTED:
        # "Keep as mine", or he typed the tag himself: it is his own now.
        row.is_kept = True
    elif row.state == SuggestionState.OPEN:
        # He typed it himself. It stays remembered, also in another spelling.
        row.state = SuggestionState.ACCEPTED
        row.existing_tag = decided.label
        row.decided_at = utc_now()
