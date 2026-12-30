"""Open and answer questions about prints affected by a late slot change."""

from uuid import UUID

from fastapi import APIRouter
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor, LinkedItem, UndoRule
from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep
from filamentry.core.errors import ConflictError, Issue, NotFoundError
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.core.quick_contracts import ReviewAnswer, UndoRef
from filamentry.filament.schemas_slots import LateSwapMove, LateSwapRequest, LateSwapResult
from filamentry.filament.slot_changes import move_late_swap
from filamentry.filament.slot_review.models import SlotReview
from filamentry.filament.slot_review.reviews import (
    SlotReviewOut,
    current_evidence,
    current_reviews,
    matching_reviews,
    pending_reviews,
)
from filamentry.filament.slots import refuse_other_printer
from filamentry.printer import service as printer
from filamentry.spools.print_contracts import UsageMove

router = APIRouter(prefix="/filament/slot-reviews", tags=["filament"])


@router.get("")
def list_slot_reviews(session: SessionDep, attempt_id: UUID | None = None) -> list[SlotReviewOut]:
    return pending_reviews(session, attempt_id=attempt_id)


@router.post("/{review_id}/answer")
def answer_slot_review(
    session: SessionDep, actor: OwnerDep, key: IdempotencyKey, review_id: UUID, body: ReviewAnswer
) -> LateSwapResult:
    return run_once(
        session,
        scope=f"filament.slot_review:{review_id}",
        key=key,
        request=body,
        result_type=LateSwapResult,
        operation=lambda: _answer(session, actor, key, review_id, body),
    )


def _refuse(code: str, message: str) -> ConflictError:
    return ConflictError(message, code=code, issues=[Issue(code=code, message=message)])


def _answer(
    session: Session, actor: Actor, key: str, review_id: UUID, body: ReviewAnswer
) -> LateSwapResult:
    printer.hold_prints(session, [body.attempt_id])
    review = session.get(SlotReview, review_id, with_for_update=True)

    if review is None:
        raise NotFoundError("This slot review is gone.", code="slot_review_missing")

    refuse_other_printer(session, printer.reported_slots(session), review.printer_id)
    number, _ = current_evidence(session, review)
    if body.attempt_id != review.attempt_id or body.settlement_number != number:
        raise _refuse("slot_review_changed", "This review changed. Open it again.")

    evidence = UsageMove(
        review.attempt_id,
        number,
        review.from_spool_id,
        review.to_spool_id,
        review.channel,
    )
    pending = current_reviews(session, matching_reviews(session, evidence))
    if not any(row.id == review_id for row in pending):
        raise _refuse("slot_review_closed", "This review was already answered or taken back.")

    if body.to_spool_id not in (None, review.to_spool_id):
        raise _refuse("slot_review_destination", "Choose the spool recorded for this swap.")

    if body.decision == "split":
        raise _refuse("slot_review_split", "Open the print to enter how much each spool used.")

    if body.grams is not None and (body.decision != "move" or body.grams != review.grams):
        raise _refuse("slot_review_whole", "Move the whole amount, or open the print to change it.")

    if body.decision == "later":
        return LateSwapResult(event_ids=[], moved=[], left_out=[], spools=[])

    if body.decision == "keep":
        name = printer.print_answers(session, {review.attempt_id})[review.attempt_id].name
        printed = LinkedItem("attempt", review.attempt_id, name or "this print")
        event_id = activity.record(
            session,
            ActivityEvent(
                actor=actor,
                action="slot.review_kept",
                target_type="attempt",
                target_id=review.attempt_id,
                sentence=t"Kept {printed} on its original spool",
                facts={"review_id": str(review.id)},
                undo=UndoRule(possible=True),
            ),
        )
        review.keep_event_id = event_id
        return LateSwapResult(
            event_id=event_id,
            undo=UndoRef(kind="activity", id=event_id),
            event_ids=[],
            moved=[],
            left_out=[],
            spools=[],
        )

    return move_late_swap(
        session,
        actor,
        LateSwapRequest(
            to_spool_id=review.to_spool_id,
            moves=[
                LateSwapMove(
                    attempt_id=review.attempt_id,
                    settlement_number=body.settlement_number,
                    from_spool_id=review.from_spool_id,
                    channel=review.channel,
                )
            ],
        ),
        key,
        reviewed=True,
    )
