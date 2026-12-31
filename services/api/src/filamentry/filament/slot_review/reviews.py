"""Read and retain slot evidence without booking any stock."""

from collections.abc import Mapping, Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEntry, ActivityFilter, ActivityResult
from filamentry.core.errors import NotFoundError
from filamentry.core.quantities import UtcInstant
from filamentry.core.quick_contracts import StockReview
from filamentry.core.signals import Provenance
from filamentry.filament.reading import spool_refs
from filamentry.filament.schemas_amounts import SpoolRefOut
from filamentry.filament.slot_review.models import SlotReview
from filamentry.printer import service as printer
from filamentry.printer.result_contracts import ReviewsAsked
from filamentry.spools import service as spools
from filamentry.spools.contracts import AttemptToReview
from filamentry.spools.print_contracts import UsageMove

KEPT = "slot.review_kept"


class SlotReviewOut(StockReview):
    slot_event_id: UUID
    started_at: UtcInstant | None
    name: str | None
    from_spool: SpoolRefOut | None
    to_spool: SpoolRefOut | None
    channel: int | None
    # Missing when the saved review no longer matches an active usage line.
    provenance: Provenance | None


def retain(
    session: Session,
    slot_event_id: UUID,
    printer_id: UUID,
    to_spool_id: UUID,
    attempts: Sequence[AttemptToReview],
) -> None:
    session.add_all(
        [
            SlotReview(
                slot_event_id=slot_event_id,
                printer_id=printer_id,
                attempt_id=attempt.attempt_id,
                settlement_number=attempt.settlement_number,
                from_spool_id=attempt.charged_spool_id,
                to_spool_id=to_spool_id,
                channel=attempt.channel,
                grams=attempt.grams,
            )
            for attempt in attempts
        ]
    )


def current_evidence(session: Session, review: SlotReview) -> tuple[int, Provenance | None]:
    """The current version of the same usage line, including a proven restoration."""
    try:
        usage = spools.attempt_usage(session, review.attempt_id)
    except NotFoundError:
        return review.settlement_number, None

    number = review.settlement_number
    line = next(
        (
            line
            for line in usage.lines
            if line.spool_id == review.from_spool_id
            and line.channel == review.channel
            and line.grams == review.grams
        ),
        None,
    )
    if line is None:
        return number, None

    if line.settlement_number <= number:
        # A slot change or its Undo can add or close another line. The ledger keeps
        # the original settlement number on this line while its evidence is unchanged.
        return usage.settlement_number, line.provenance

    moved = event(session, review.move_event_id)

    if moved is not None and moved.result is ActivityResult.UNDONE:
        latest, _ = activity.list_events(
            session,
            ActivityFilter(
                item_ids=(review.attempt_id,),
                actions=("ledger.corrected", "ledger.undone", "ledger.put_back", "ledger.consumed"),
            ),
            limit=1,
        )
        if latest and latest[0].id == moved.undo.by_event_id:
            return usage.settlement_number, line.provenance

    return number, None


def event(session: Session, event_id: UUID | None) -> ActivityEntry | None:
    if event_id is None:
        return None

    try:
        return activity.get_event(session, event_id)
    except NotFoundError:
        return None


def unanswered(session: Session, review: SlotReview) -> bool:
    return all(
        entry is None or entry.result is ActivityResult.UNDONE
        for entry in (event(session, review.keep_event_id), event(session, review.move_event_id))
    )


def current_reviews(session: Session, rows: Sequence[SlotReview]) -> list[SlotReview]:
    """Only the newest effective placement can ask about the same line and destination."""
    latest: dict[tuple[UUID, UUID, UUID, UUID, int | None], tuple[ActivityEntry, SlotReview]] = {}
    for row in rows:
        placed = event(session, row.slot_event_id)
        if placed is None or placed.result is ActivityResult.UNDONE:
            continue

        key = (row.printer_id, row.attempt_id, row.from_spool_id, row.to_spool_id, row.channel)
        previous = latest.get(key)
        rank = (placed.recorded_at, placed.id, row.id)
        if previous is None or rank > (previous[0].recorded_at, previous[0].id, previous[1].id):
            latest[key] = (placed, row)

    return [row for _, row in latest.values() if unanswered(session, row)]


def answer_reviews(session: Session, asked: ReviewsAsked) -> None:
    asked.reviews.extend(pending_reviews(session, attempt_id=asked.attempt_id))


def pending_reviews(session: Session, *, attempt_id: UUID | None = None) -> list[SlotReviewOut]:
    """Public read for the review screen and for the shared print facts."""
    query = select(SlotReview)
    if attempt_id is None:
        current_printer = printer.reported_slots(session).source.slots_id
        query = query.where(SlotReview.printer_id == current_printer)
    else:
        query = query.where(SlotReview.attempt_id == attempt_id)

    rows = current_reviews(session, list(session.scalars(query.order_by(SlotReview.id))))
    names = printer.print_answers(session, {row.attempt_id for row in rows})
    refs = spool_refs(
        session, {spool for row in rows for spool in (row.from_spool_id, row.to_spool_id)}
    )

    found = []

    for row in rows:
        if row.attempt_id not in names:
            continue

        number, provenance = current_evidence(session, row)
        found.append(
            SlotReviewOut(
                review_id=row.id,
                slot_event_id=row.slot_event_id,
                started_at=names[row.attempt_id].started_at,
                attempt_id=row.attempt_id,
                settlement_number=number,
                from_spool_id=row.from_spool_id,
                to_spool_id=row.to_spool_id,
                grams=row.grams if provenance is not None else None,
                name=names[row.attempt_id].name,
                from_spool=refs.get(row.from_spool_id),
                to_spool=refs.get(row.to_spool_id),
                channel=row.channel,
                provenance=provenance,
            )
        )

    return found


def matching_reviews(session: Session, move: UsageMove) -> list[SlotReview]:
    """Recheck a deferred answer after the ledger has locked the print and slots."""
    rows = session.scalars(
        select(SlotReview)
        .where(
            SlotReview.attempt_id == move.attempt_id,
            SlotReview.from_spool_id == move.from_spool_id,
            SlotReview.to_spool_id == move.to_spool_id,
            SlotReview.channel.is_not_distinct_from(move.channel),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    return list(rows)


def remember_moves(reviews: Sequence[SlotReview], entries: Mapping[UUID, UUID]) -> None:
    """The existing single and bulk move path both close matching questions."""
    for row in reviews:
        row.move_event_id = entries[row.attempt_id]
