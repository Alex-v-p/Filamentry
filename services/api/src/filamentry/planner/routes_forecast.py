"""Current queue facts, independent of whether the owner chose a schedule."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from filamentry.core.database import SessionDep
from filamentry.core.idempotency import fingerprint
from filamentry.core.quick_contracts import ForecastRow, QueueItem
from filamentry.imports.contracts import EstimateState
from filamentry.library import service as library
from filamentry.planner.accepting.holding import reserved_for
from filamentry.planner.follow.facts import PlanNow
from filamentry.planner.follow.forecast import forecast_of
from filamentry.planner.models import QueueRow
from filamentry.planner.problem.basis import basis_of
from filamentry.planner.problem.book import RunInBook, Stage
from filamentry.planner.problem.build import PlanQuestion, ask, planner_now
from filamentry.planner.problem.eligible import BEFORE, FIT, SLICE, readiness
from filamentry.planner.problem.room import room_for
from filamentry.planner.queue.reading import list_items

router = APIRouter(prefix="/planner/queue", tags=["planner"])


class QueueRun(ForecastRow):
    retry_for: UUID | None = None
    retry_saved: bool = Field(default_factory=bool)
    missing_part_id: UUID | None = None
    pieces: int | None = None
    attempt_id: UUID | None = None
    plate_id: UUID | None = None
    plate_name: str | None = None
    copy_number: int | None = None
    is_demo: bool = Field(default_factory=bool)


class QueueForecast(BaseModel):
    basis: str
    next_run_id: UUID | None
    items: list[QueueItem] = Field(default_factory=list)
    rows: list[QueueRun]
    ready: int
    waiting: int


@router.get("/forecast")
def queue_forecast(session: SessionDep) -> QueueForecast:
    return read_forecast(session, list_items(session))


def _figures(question: PlanQuestion, run: RunInBook) -> tuple[int | None, Decimal | None]:
    # FiguresReader only feeds open copies to the solver. A running copy has
    # already left that set, and can have started without a reservation.
    if run.stage is Stage.PRINTING and run.attempt:
        plate = question.book.plates.get(run.plate_id)
        duration = (
            plate.duration_s
            if plate and not plate.estimate_stale and not plate.holds_older_version
            else None
        )
        return duration, run.attempt.start_grams

    facts = question.figures.get(run.run_id)
    if facts is None or facts.is_placeholder or facts.holds_older_version:
        return None, None

    if facts.state is EstimateState.INCOMPLETE:
        # Keep the known half visible, but never combine contradictory totals.
        plate = question.book.plates.get(run.plate_id)
        if plate is None or plate.holds_older_version:
            return None, None

        # Imports already removed conflicting amounts and totals that omit colour waste.
        return plate.duration_s, plate.total_grams

    if facts.waste_missing:
        return facts.duration_s, None

    if not facts.channels or any(line.grams is None for line in facts.channels):
        return facts.duration_s, None

    return facts.duration_s, sum(
        (line.grams for line in facts.channels if line.grams is not None), Decimal(0)
    )


def _reason(question: PlanQuestion, run: RunInBook) -> str | None:
    if run.is_left_out:
        return "Skipped for now."

    if not run.is_stored:
        return "Waiting for this copy to be saved."

    if question.book.fit_check_before(run.run_id) is not None:
        return FIT

    if run.run_id in question.left_out:
        return BEFORE

    facts = question.figures[run.run_id]
    if facts.is_placeholder or facts.holds_older_version or facts.state is None:
        return SLICE

    if facts.state is EstimateState.INCOMPLETE:
        duration, grams = _figures(question, run)
        if duration is None:
            return "Print time unknown."
        return "Check the grams for each colour." if grams is not None else "Check the grams."

    if facts.state is not EstimateState.CURRENT:
        return "Check the older figures or add a new slice."

    return None


def read_forecast(session: Session, items: Sequence[QueueItem]) -> QueueForecast:
    """Queue wishes supply identity and priority. Older projects work without a wish."""
    question = ask(session, planner_now(session), for_queue=True)
    book = question.book
    by_run = {run_id: item for item in items for run_id in item.run_ids}
    by_project = {item.project_id: item for item in items if item.project_id is not None}
    priority = {item.item_id: i for i, item in enumerate(items)}
    positions: dict[UUID, int] = {}
    starts: dict[UUID, datetime | None] = {}

    scheduled = {} if question.accepted is None else {r.run_id: r for r in question.accepted.runs}
    if question.accepted is not None:
        now = PlanNow(session, question.accepted)
        if now.is_followed and not now.needs_new_plan:
            for one in forecast_of(now).runs:
                positions[one.run_id] = one.place
                if not question.bed.end_is_unknown and not one.starts_tentative:
                    starts[one.run_id] = one.starts_at

    # Collapse the attempts of a copy only here. History and its outstanding holds stay intact.
    replaced = {r.retry_of_id for r in book.runs.values() if r.retry_of_id is not None}
    copies = [r for r in book.runs.values() if r.run_id not in replaced]
    rank = {UUID(r.id): r.rank for r in question.problem.runs}

    def item_id(run: RunInBook) -> UUID:
        item = by_run.get(run.run_id)
        if item is None and run.project_id is not None:
            item = by_project.get(run.project_id)
        return item.item_id if item else run.project_id or run.run_id

    def order(run: RunInBook) -> tuple[int, int, int, str]:
        return (
            priority.get(item_id(run), len(items)),
            positions.get(run.run_id, len(positions) + 1),
            rank.get(run.run_id, len(rank)),
            str(run.run_id),
        )

    copies.sort(key=order)
    excluded = {
        str(run.run_id): why
        for run in copies
        if run.is_open and (why := _reason(question, run)) is not None
    }
    terminal_states = {
        item.item_id: item.state
        for item in items
        if item.state in ("removed", "stopped", "complete")
    }
    skipped = {item.item_id for item in items if item.state == "skipped"}
    for run in copies:
        if run.is_open and item_id(run) in terminal_states:
            excluded[str(run.run_id)] = "No longer in the queue."
        elif run.is_open and item_id(run) in skipped:
            excluded[str(run.run_id)] = "Skipped for now."

    # The solver plans a replacement. For a read we need stock *without* releasing any holds.
    free = {
        str(key): room_for(stock, (), wanted_by_others_g=Decimal(0))
        for key, stock in question.stock.items()
    }
    actual = reserved_for(session, list(book.runs))
    # A weighing may have invalidated old promises. Keep showing the actual holds, but
    # only count them as usable when the stock service can back the whole group.
    held = {
        (str(line.planned_run_id), line.channel or 1, str(key)): line.grams
        for key, stock in question.stock.items()
        if stock.available_g is not None
        and sum((one.grams for one in stock.held), Decimal(0)) <= stock.available_g
        for line in stock.held
    }
    totals: defaultdict[UUID, Decimal] = defaultdict(Decimal)
    estimates: defaultdict[UUID, Decimal] = defaultdict(Decimal)
    for line in actual:
        totals[line.planned_run_id] += line.reserved_g
        estimates[line.planned_run_id] += line.estimate_g

    problem = replace(
        question.problem,
        runs=tuple(sorted(question.problem.runs, key=lambda r: order(book.runs[UUID(r.id)]))),
        spools=tuple(
            replace(spool, available_g=free[spool.id], new_g=None, held=())
            for spool in question.problem.spools
        ),
    )
    waiting = readiness(problem, held=held, excluded=excluded)
    rows: list[QueueRun] = []
    for run in copies:
        key = run.run_id
        reason = waiting.get(str(key))
        state = "waiting" if reason else "ready"
        duration, estimate = _figures(question, run)
        start = starts.get(key) if not reason else None
        if run.is_open and item_id(run) in terminal_states:
            state = terminal_states[item_id(run)]
            reason = None
        elif not run.is_open:
            state = {
                Stage.PRINTING: "running",
                Stage.DONE: "complete",
                Stage.TO_CONFIRM: "waiting",
                Stage.NOT_GOOD: "stopped",
            }[run.stage]
            reason = "Result still open." if run.stage is Stage.TO_CONFIRM else None
            start = run.attempt.started_at if run.attempt else None
            estimate = estimates.get(key, estimate)
            if key in scheduled:
                duration = scheduled[key].duration_s

        previous = book.runs.get(run.retry_of_id) if run.retry_of_id else None
        rows.append(
            QueueRun(
                retry_for=previous.attempt.attempt_id
                if previous and previous.attempt and run.is_open
                else None,
                retry_saved=bool(previous and run.is_stored),
                item_id=item_id(run),
                run_id=key,
                pieces=sum(part.copies for part in book.plates[run.plate_id].contents) or None
                if run.plate_id in book.plates
                else None,
                plate_id=run.plate_id,
                plate_name=book.plates[run.plate_id].name if run.plate_id in book.plates else None,
                copy_number=run.copy_number,
                is_demo=run.is_demo,
                attempt_id=run.attempt.attempt_id if run.attempt else None,
                state=state,
                reasons=[reason] if reason else [],
                duration_s=duration,
                starts_at=start,
                estimate_g=estimate,
                reserved_g=totals.get(key),
            )
        )

    # Closed projects can already have dropped out of the scheduler's book.
    for item in items:
        terminal = item.state in ("removed", "stopped", "complete")
        for run_id in item.run_ids:
            if run_id in book.runs:
                continue

            rows.append(
                QueueRun(
                    item_id=item.item_id,
                    run_id=run_id,
                    state=item.state if terminal else "waiting",
                    reasons=item.reasons or ([] if terminal else ["Check the queued plate."]),
                    duration_s=None,
                    starts_at=None,
                    estimate_g=None,
                    reserved_g=None,
                )
            )

        if item.missing_part_ids:
            wish = session.get(QueueRow, item.item_id)
            parts = library.parts_of(session, wish.model_id) if wish else []
            names = {part.part_id: part.name for part in parts}
            for number, part_id in enumerate(item.missing_part_ids, 1):
                rows.append(
                    QueueRun(
                        item_id=item.item_id,
                        run_id=None,
                        missing_part_id=part_id,
                        plate_name=names.get(part_id) or f"Part {number}",
                        state=item.state if terminal else "waiting",
                        reasons=item.reasons if wish and wish.reason else ["Needs a plate."],
                        duration_s=None,
                        starts_at=None,
                        estimate_g=None,
                        reserved_g=None,
                    )
                )
            continue
        if item.run_ids:
            continue

        rows.append(
            QueueRun(
                item_id=item.item_id,
                run_id=None,
                state=item.state if terminal else "waiting",
                reasons=item.reasons or ([] if terminal else ["A part still needs a plate."]),
                duration_s=None,
                starts_at=None,
                estimate_g=None,
                reserved_g=None,
            )
        )

    return QueueForecast(
        basis=fingerprint(
            {
                "plan": basis_of(question).fingerprint,
                "items": [(item.item_id, item.version) for item in items],
            }
        ),
        next_run_id=next((r.run_id for r in rows if r.state == "ready"), None),
        items=list(items),
        rows=rows,
        ready=sum(r.state == "ready" for r in rows),
        waiting=sum(r.state == "waiting" and not r.missing_part_id for r in rows),
    )
