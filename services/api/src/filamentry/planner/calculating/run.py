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
from filamentry.planner.calculating.subset import (
    check_coverage,
    conflicts,
    has_independent_work,
    subset,
)
from filamentry.planner.engine.types import PlanResult
from filamentry.planner.explain.changes import no_plan_view, smallest_changes
from filamentry.planner.explain.names import PlanNames
from filamentry.planner.explain.plan_views import not_stored
from filamentry.planner.plan_contracts import (
    BUSY_STATES,
    CalculationKind,
    CalculationOutcome,
    CalculationState,
    CauseCode,
    DraftKind,
    NewPlan,
    StoredPlan,
)
from filamentry.planner.plan_models import CalculationRow
from filamentry.planner.problem.added_prints import add_missing_prints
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


def _earlier_version(session: Session, request: CalculationRequest) -> StoredPlan | None:
    """ "Propose this order again" names that version (``versions.propose_again``)."""
    if request.cause is not CauseCode.EARLIER_VERSION or request.proposal_id is None:
        return None

    return plan_store.read_plan(session, request.proposal_id)


def _calculate_proposal(
    context: JobContext, calculation_id: UUID, *, retry_stale: bool = True
) -> None:
    factory = context.session_factory

    with factory() as session:
        _one_moment(session)
        row = session.get_one(CalculationRow, calculation_id)
        if row.state not in BUSY_STATES:
            return

        request = CalculationRequest.model_validate(row.request)
        limit_s = row.limit_s
        switches = request.night_switches
        question = ask(
            session,
            planner_now(session),
            night_switches=None if switches is None else switches.to_switches(),
            in_order_of=_earlier_version(session, request),
            budget=budget_for(limit_s),
        )
        why_not = question.why_not

    if why_not is not None:
        _finish(factory, calculation_id, why_not, {})
        return

    question = subset(question)
    if not question.problem.runs:
        _finish(factory, calculation_id, CalculationOutcome.NOTHING_TO_PLAN, {})
        return

    started = time.monotonic()
    checkpoint = _still_wanted(context)
    answers = solve([question.problem], limit_s=limit_s, while_waiting=checkpoint)

    blocked = conflicts(answers[0]) if answers else {}
    if blocked and has_independent_work(question.problem, set(blocked)):
        # One bounded retry. Keep the original refusal when no independent branch remains.
        other = subset(question, blocked)
        remaining = limit_s - (time.monotonic() - started)
        if 0 < len(other.problem.runs) < len(question.problem.runs) and remaining > 0:
            alternative = solve([other.problem], limit_s=remaining, while_waiting=checkpoint)
            if alternative and alternative[0].planned and has_a_plan(alternative[0]):
                question, answers = other, alternative

    with unit_of_work(factory) as session:
        if _store_answer(session, calculation_id, request, question, answers, retry_stale):
            return

    # Release the transaction before reading a fresh snapshot and running the solver again.
    _calculate_proposal(context, calculation_id, retry_stale=False)


def _store_answer(
    session: Session,
    calculation_id: UUID,
    request: CalculationRequest,
    question: PlanQuestion,
    answers: list[PlanResult] | None,
    retry_stale: bool,
) -> bool:
    """False only when another calculation from fresh inputs is needed."""
    plan_store.lock_planner(session)
    row = _busy_row(session, calculation_id)

    # Cancelled or replaced while the solver worked.
    if row is None:
        return True

    basis = basis_of(question)
    row.input_fingerprint = basis.fingerprint

    if answers is None:
        row.stopped_by_clock = True
        _end(row, CalculationOutcome.TIME_WAS_UP, {})
        return True

    [result] = answers
    row.steps = result.steps
    row.stopped_by_clock = result.stopped_by_clock

    if ran_out_of_time(result):
        _end(row, CalculationOutcome.TIME_WAS_UP, {})
        return True

    # Nothing is planned on an old answer.
    if basis_now(session).fingerprint != basis.fingerprint:
        if retry_stale:
            return False

        _end(row, CalculationOutcome.INPUT_CHANGED, {})
        return True

    check_coverage(question, result)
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
        return True

    facts: dict[str, Any] = {"is_proven": plan.is_proven}

    # A proposal for other nights carries its switches, so that accepting it saves them.
    if question.night_switches is None and is_same_plan(question, plan):
        facts["draft_was_saved"] = _save_draft(session, plan)
        _end(row, CalculationOutcome.SAME_AS_ACCEPTED, facts)
        return True

    # So that a second try can be pinned or left out from its proposal.
    add_missing_prints(session, [one for one in plan.runs if one.try_number > 1])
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
    return True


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
        if why_not is None and not columns[0].question.problem.runs:
            why_not = CalculationOutcome.NOTHING_TO_PLAN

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
