"""The job that calculates: the solver in its own process, which can be stopped.

Three short transactions around the solver: read the question, keep nothing open while it works,
and store the answer only when the question is still the same.
"""

import logging
import time
from collections.abc import Callable
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import (
    JobCancelled,
    JobContext,
    JobReleased,
    PermanentJobError,
    is_lost_run,
)
from filamentry.planner import draft as stored_draft
from filamentry.planner import nights, plan_store
from filamentry.planner.calculating.causes import causes_of
from filamentry.planner.calculating.limits import budget_for, nights_budget
from filamentry.planner.calculating.new_plan import (
    About,
    has_a_plan,
    is_same_plan,
    late_s,
    make_plan,
    ran_out_of_time,
)
from filamentry.planner.calculating.solver_process import solve
from filamentry.planner.engine.types import PlanResult
from filamentry.planner.explain.changes import no_plan_view, smallest_changes
from filamentry.planner.explain.names import PlanNames
from filamentry.planner.explain.plan_views import not_stored
from filamentry.planner.models import RunRow
from filamentry.planner.plan_contracts import (
    BUSY_STATES,
    CalculationKind,
    CalculationOutcome,
    CalculationState,
    DraftKind,
    NewPlan,
)
from filamentry.planner.plan_models import CalculationRow
from filamentry.planner.problem.basis import basis_now, basis_of
from filamentry.planner.problem.build import PlanQuestion, ask, planner_now
from filamentry.planner.schemas_calculate import CalculationRequest, NightsRequest

logger = logging.getLogger(__name__)

CALCULATE_JOB = "planner.calculate"

# How often the job asks whether it was cancelled. Each time renews its lease as well.
_ASK_EVERY_S = 1.0


def calculate_job(context: JobContext, payload: dict[str, Any]) -> None:
    """``payload`` names the ``CalculationRow``. Safe to run twice: after an outage or a restart it
    starts again, and the accepted plan is untouched."""
    calculation_id = UUID(payload["calculation_id"])

    try:
        _calculate(context, calculation_id)
    except JobCancelled, JobReleased:
        raise
    except Exception as error:
        # The database went away: the job runs again, and so does the calculation.
        if is_lost_run(error):
            raise

        logger.exception("Calculation %s failed", calculation_id)
        _mark_failed(context.session_factory, calculation_id)

        raise PermanentJobError("The calculation stopped by a fault of the app.") from error


def _calculate(context: JobContext, calculation_id: UUID) -> None:
    kind = _begin(context.session_factory, calculation_id)

    if kind is None:
        return

    if kind is CalculationKind.NIGHTS:
        _calculate_nights(context, calculation_id)
    else:
        _calculate_proposal(context, calculation_id)


def _begin(factory: sessionmaker[Session], calculation_id: UUID) -> CalculationKind | None:
    """None: it was cancelled or replaced before it began."""
    with unit_of_work(factory) as session:
        plan_store.lock_planner(session)
        row = session.get(CalculationRow, calculation_id)

        if row is None or row.state not in BUSY_STATES:
            return None

        row.state = CalculationState.RUNNING
        row.started_at = utc_now()

        return CalculationKind(row.kind)


def _one_moment(session: Session) -> None:
    """Everything is read as it was at one moment, so that a question never mixes two of them."""
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})


def _still_wanted(context: JobContext) -> Callable[[], None]:
    asked_at = time.monotonic()

    def look() -> None:
        nonlocal asked_at

        if time.monotonic() - asked_at >= _ASK_EVERY_S:
            asked_at = time.monotonic()
            context.checkpoint()

    return look


# --- A proposal -----------------------------------------------------------------------------------


def _calculate_proposal(context: JobContext, calculation_id: UUID) -> None:
    factory = context.session_factory

    with factory() as session:
        _one_moment(session)
        row = session.get_one(CalculationRow, calculation_id)
        request = CalculationRequest.model_validate(row.request)
        limit_s = row.limit_s
        switches = request.night_switches
        question = ask(
            session,
            planner_now(session),
            night_switches=None if switches is None else switches.to_switches(),
            budget=budget_for(limit_s),
        )
        why_not = question.why_not

    if why_not is not None:
        _finish(factory, calculation_id, why_not, {})
        return

    answers = solve([question.problem], limit_s=limit_s, while_waiting=_still_wanted(context))

    with unit_of_work(factory) as session:
        _store_answer(session, calculation_id, request, question, answers)


def _store_answer(
    session: Session,
    calculation_id: UUID,
    request: CalculationRequest,
    question: PlanQuestion,
    answers: list[PlanResult] | None,
) -> None:
    plan_store.lock_planner(session)
    row = _busy_row(session, calculation_id)

    # Cancelled or replaced while the solver worked.
    if row is None:
        return

    basis = basis_of(question)
    row.input_fingerprint = basis.fingerprint

    if answers is None:
        row.stopped_by_clock = True
        _end(row, CalculationOutcome.TIME_WAS_UP, {})
        return

    [result] = answers
    row.steps = result.steps
    row.stopped_by_clock = result.stopped_by_clock

    if ran_out_of_time(result):
        _end(row, CalculationOutcome.TIME_WAS_UP, {})
        return

    # Nothing is planned on an old answer.
    if basis_now(session).fingerprint != basis.fingerprint:
        _end(row, CalculationOutcome.INPUT_CHANGED, {})
        return

    about = About(
        causes=causes_of(question, request),
        project_id=request.project_id,
        plate_id=request.plate_id,
        calculation_id=calculation_id,
    )
    plan = make_plan(session, question, result, about)
    names = PlanNames(session, plan, question.accepted)

    if not has_a_plan(result):
        no_plan = no_plan_view(names, question, result)
        _end(row, CalculationOutcome.NO_PLAN, {"no_plan": no_plan.model_dump(mode="json")})
        return

    facts: dict[str, Any] = {"is_proven": plan.is_proven}

    # A proposal for other nights carries its switches, so that accepting it saves them.
    if question.night_switches is None and is_same_plan(plan, question.accepted):
        facts["draft_was_saved"] = _save_draft(session, plan)
        _end(row, CalculationOutcome.SAME_AS_ACCEPTED, facts)
        return

    _add_second_tries(session, question)
    now = planner_now(session)
    plan_id = plan_store.store_proposal(session, plan, now)
    shown = not_stored(plan, question.accepted, now)
    facts |= {
        "proposal_id": str(plan_id),
        "late_s": late_s(result),
        "changes": [
            one.model_dump(mode="json") for one in smallest_changes(names, question, shown, result)
        ],
    }
    _end(row, CalculationOutcome.NEW_PLAN, facts)


def _save_draft(session: Session, plan: NewPlan) -> bool:
    """The plan stays as it is, so only the projects get these changes (D5, "Calculate again gives
    the same plan while the draft isn't empty")."""
    # A pin and the project that goes first belong to a plan. They stay in the draft.
    of_a_plan = (DraftKind.PIN, DraftKind.PROJECT_FIRST)
    drafted = {
        name: value
        for name, value in stored_draft.used_changes(session).items()
        if value["kind"] not in of_a_plan and plan.draft.get(name) == value
    }

    if not drafted:
        return False

    stored_draft.store_in_projects(session, drafted)

    return True


def _add_second_tries(session: Session, question: PlanQuestion) -> None:
    """The second try of a plate gets its record with the proposal that plans it, so that it can be
    pinned or left out. It is on the planning list because of what happened, not by a wish."""
    for run in question.book.open_runs:
        if run.is_stored or run.retry_of_id is None:
            continue

        # Two proposals from the same facts add the same print.
        if session.get(RunRow, run.run_id) is not None:
            continue

        session.add(
            RunRow(
                id=run.run_id,
                project_id=run.project_id,
                plate_id=run.plate_id,
                copy_number=run.copy_number,
                try_number=run.try_number,
                retry_of_id=run.retry_of_id,
                is_demo=run.is_demo,
            )
        )

    session.flush()


# --- Nights ---------------------------------------------------------------------------------------


def _calculate_nights(context: JobContext, calculation_id: UUID) -> None:
    factory = context.session_factory

    with factory() as session:
        _one_moment(session)
        row = session.get_one(CalculationRow, calculation_id)
        request = NightsRequest.model_validate(row.request)
        limit_s = row.limit_s
        columns = nights.ask_all(session, request.settings, nights_budget(limit_s))
        why_not = columns[0].question.why_not

    if why_not is not None:
        _finish(factory, calculation_id, why_not, {})
        return

    answers = solve(
        [column.question.problem for column in columns],
        limit_s=limit_s,
        while_waiting=_still_wanted(context),
    )

    with unit_of_work(factory) as session:
        plan_store.lock_planner(session)
        found = _busy_row(session, calculation_id)

        if found is None:
            return

        if answers is None:
            found.stopped_by_clock = True
            _end(found, CalculationOutcome.TIME_WAS_UP, {})
            return

        found.steps = sum(answer.steps for answer in answers)
        found.stopped_by_clock = any(answer.stopped_by_clock for answer in answers)
        view = nights.compare(session, columns, answers)
        _end(found, CalculationOutcome.NEW_PLAN, {"nights": view.model_dump(mode="json")})


# --- How it ended ---------------------------------------------------------------------------------


def _busy_row(session: Session, calculation_id: UUID) -> CalculationRow | None:
    row = session.get(CalculationRow, calculation_id, populate_existing=True)

    return row if row is not None and row.state in BUSY_STATES else None


def _end(row: CalculationRow, outcome: CalculationOutcome, result: dict[str, Any]) -> None:
    row.state = CalculationState.DONE
    row.outcome = outcome
    row.ended_at = utc_now()
    row.result = result


def _finish(
    factory: sessionmaker[Session],
    calculation_id: UUID,
    outcome: CalculationOutcome,
    result: dict[str, Any],
) -> None:
    with unit_of_work(factory) as session:
        plan_store.lock_planner(session)
        row = _busy_row(session, calculation_id)

        if row is not None:
            _end(row, outcome, result)


def _mark_failed(factory: sessionmaker[Session], calculation_id: UUID) -> None:
    with unit_of_work(factory) as session:
        plan_store.lock_planner(session)
        row = _busy_row(session, calculation_id)

        if row is not None:
            row.state = CalculationState.FAILED
            row.ended_at = utc_now()
