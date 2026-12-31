"""A plan with changes that aren't saved. It is never stored and replaces nothing."""

import base64
import binascii
import json
from dataclasses import replace
from hashlib import sha256
from typing import Any
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError
from filamentry.planner import nights, preferences
from filamentry.planner.calculating.limits import PREVIEW_LIMIT_S, preview_budget
from filamentry.planner.calculating.new_plan import (
    About,
    has_a_plan,
    is_same_plan,
    late_s,
    make_plan,
    ran_out_of_time,
)
from filamentry.planner.calculating.solver_process import solve
from filamentry.planner.calculating.subset import check_coverage, subset
from filamentry.planner.engine.types import PlanResult
from filamentry.planner.explain.changes import no_plan_view
from filamentry.planner.explain.names import PlanNames
from filamentry.planner.explain.plan_views import PlanReader, moves_of, not_stored
from filamentry.planner.explain.sentences import compared_headline, end_headline
from filamentry.planner.explain.two_sources import moves_without_times
from filamentry.planner.follow.plan_clock import are_on_two_clocks
from filamentry.planner.models import ProjectPlateRow, ProjectRow
from filamentry.planner.plan_contracts import (
    Cause,
    CauseCode,
    DraftKind,
    NewPlan,
    PlanBasis,
    PlanRefusal,
)
from filamentry.planner.problem.basis import basis_now
from filamentry.planner.problem.build import PlanQuestion, ask, planner_now
from filamentry.planner.problem.hours import longest_between_nights_s
from filamentry.planner.schemas_calculate import (
    DraftPreview,
    FitPreview,
    PreviewChange,
    PreviewView,
    RulesPreview,
)
from filamentry.planner.schemas_draft import DraftChange, OvernightChange
from filamentry.planner.schemas_plan import TotalsView

_READ_CHANGE: TypeAdapter[PreviewChange] = TypeAdapter(PreviewChange)


def preview(session: Session, change: PreviewChange) -> PreviewView:
    """Within 10 s, else ``took_too_long``."""
    return _preview(session, change)


def preview_now(session: Session) -> PreviewView:
    """What the plan would become by the facts of now, such as after weighing a spool."""
    return _preview(session, None)


def plan_of_offer(session: Session, offer: str) -> NewPlan:
    """The plan that a preview showed, for "Accept change" without a proposal.

    It is calculated again, because nothing of a preview is stored, and it is refused with
    ``plan_changed`` when anything differs. Call it before taking a lock: it can take 10 s. Its
    ``basis`` still has to be compared under the planner's lock, like that of a proposal.
    """
    change, basis, fingerprint = _read_offer(offer)
    basis_before = _basis_before(session, change)
    question = subset(_question(session, change), preview_misfit=isinstance(change, FitPreview))
    changed = ConflictError(
        "Something changed since. Look at the new plan first.", code=PlanRefusal.PLAN_CHANGED
    )

    if question.why_not is not None or not question.problem.runs:
        raise changed

    answers = _solve(question)

    if answers is None or not has_a_plan(answers) or ran_out_of_time(answers):
        raise changed

    plan = _plan(session, question, answers, change, basis_before)

    if (plan.basis.fingerprint, _fingerprint(plan)) != (basis, fingerprint):
        raise changed

    return plan


# --- Asking ---------------------------------------------------------------------------------------


def _question(session: Session, change: PreviewChange | None) -> PlanQuestion:
    now = planner_now(session)
    budget = preview_budget()

    match change:
        case RulesPreview():
            settings = change.settings.to_values(preferences.get_preferences(session))

            return ask(
                session,
                now,
                changes=_always(session, change.always_overnight_plate_ids),
                settings=settings,
                budget=budget,
            )
        case DraftPreview():
            return ask(session, now, changes=change.changes, budget=budget)
        case FitPreview():
            misfits = {change.run_id: change.new_version_at}

            return ask(session, now, misfits=misfits, budget=budget)
        case None:
            return ask(session, now, budget=budget)


def _basis_before(session: Session, change: PreviewChange | None) -> PlanBasis | None:
    """What an answer about a fit rests on: everything but that answer, because accepting compares
    it before the answer is saved. None: the question of the preview says it itself.

    Read before the question, so that a change in between is refused and never missed.
    """
    return basis_now(session) if isinstance(change, FitPreview) else None


def _always(session: Session, plate_ids: list[UUID]) -> list[DraftChange]:
    """The exception belongs to the plate in its project, so to each open one that has it."""
    rows = session.execute(
        select(ProjectPlateRow.project_id, ProjectPlateRow.plate_id)
        .join(ProjectRow, ProjectRow.id == ProjectPlateRow.project_id)
        .where(ProjectRow.state == "open", ProjectPlateRow.plate_id.in_(plate_ids))
    )

    return [
        OvernightChange(
            kind=DraftKind.OVERNIGHT, project_id=project_id, plate_id=plate_id, overnight="always"
        )
        for project_id, plate_id in rows
    ]


def _solve(question: PlanQuestion) -> PlanResult | None:
    # After this time the page goes on without an answer, so the process has no time beyond it.
    answers = solve([question.problem], limit_s=PREVIEW_LIMIT_S, grace_s=0)

    return None if answers is None else answers[0]


def _plan(
    session: Session,
    question: PlanQuestion,
    result: PlanResult,
    change: PreviewChange | None,
    basis_before: PlanBasis | None,
) -> NewPlan:
    check_coverage(question, result)
    plan = make_plan(session, question, result, _about(change))

    return plan if basis_before is None else replace(plan, basis=basis_before)


def _about(change: PreviewChange | None) -> About:
    match change:
        case RulesPreview():
            code = CauseCode.RULES
        case DraftPreview():
            code = CauseCode.PLATES_CHANGED
        case FitPreview():
            code = CauseCode.DID_NOT_FIT
        case None:
            code = CauseCode.CALCULATED_AGAIN

    return About((Cause(code),))


# --- Answering ------------------------------------------------------------------------------------


def _preview(session: Session, change: PreviewChange | None) -> PreviewView:
    basis_before = _basis_before(session, change)
    question = subset(_question(session, change), preview_misfit=isinstance(change, FitPreview))

    if question.why_not is not None:
        # The page asks when the print ends, or for the hours, before it asks for a preview.
        raise ConflictError("Nothing can be calculated yet.", code=question.why_not)

    if not question.problem.runs:
        return _nothing(question, took_too_long=False)

    too_long = (
        () if question.settings.prints_may_run_overnight else nights.too_long_for_a_day(question)
    )
    result = _solve(question)

    if result is None or ran_out_of_time(result):
        return _nothing(question, took_too_long=True)

    plan = _plan(session, question, result, change, basis_before)
    accepted = question.accepted
    names = PlanNames(session, plan, accepted)
    longest_s = longest_between_nights_s(question.settings)
    found = _nothing(question, took_too_long=False)
    found.too_long_for_a_day = nights.plates_named(names, plan, too_long)
    found.longest_between_nights_s = longest_s

    if not has_a_plan(result):
        found.no_plan = no_plan_view(names, question, result)

        return found

    shown = not_stored(plan, accepted, question.now)
    found.is_same_as_accepted = is_same_plan(question, plan)
    has_two_clocks = accepted is not None and are_on_two_clocks(accepted, plan)
    found.headline = (
        end_headline(plan.totals, question.now)
        if accepted is None or has_two_clocks
        else compared_headline(accepted.totals, plan.totals)
    )
    found.totals = TotalsView.model_validate(plan.totals)
    found.late_s = late_s(result) or None
    found.moves = [] if accepted is None else moves_of(names, accepted, shown)

    if has_two_clocks:
        found.moves = moves_without_times(found.moves)

    found.rows = PlanReader(session, shown, names=names).rows()
    found.offer = _offer(change, plan)

    return found


def _nothing(question: PlanQuestion, *, took_too_long: bool) -> PreviewView:
    accepted = question.accepted

    return PreviewView(
        took_too_long=took_too_long,
        is_same_as_accepted=False,
        offer=None,
        headline=None,
        totals=None,
        totals_before=(
            None
            if accepted is None or took_too_long
            else TotalsView.model_validate(accepted.totals)
        ),
        late_s=None,
        moves=[],
        rows=[],
        no_plan=None,
        too_long_for_a_day=[],
        longest_between_nights_s=None,
    )


# --- An offer -------------------------------------------------------------------------------------


def _offer(change: PreviewChange | None, plan: NewPlan) -> str | None:
    """Only for what is accepted without a proposal: a weighing, and a part that doesn't fit. A
    rule or a value of the draft is saved first."""
    has_something = any(run.place is not None and not run.had_started for run in plan.runs)

    if isinstance(change, (RulesPreview, DraftPreview)) or not has_something:
        return None

    content = {
        "change": None if change is None else change.model_dump(mode="json"),
        "basis": plan.basis.fingerprint,
        "plan": _fingerprint(plan),
    }

    return base64.urlsafe_b64encode(json.dumps(content).encode()).decode()


def _read_offer(offer: str) -> tuple[PreviewChange | None, str, str]:
    try:
        content: dict[str, Any] = json.loads(base64.urlsafe_b64decode(offer.encode()))
        change = content["change"]

        return (
            None if change is None else _READ_CHANGE.validate_python(change),
            str(content["basis"]),
            str(content["plan"]),
        )
    except (binascii.Error, ValueError, KeyError, TypeError) as error:
        raise ConflictError(
            "This plan isn't there any more.", code=PlanRefusal.PLAN_CHANGED
        ) from error


def _fingerprint(plan: NewPlan) -> str:
    """What the owner saw of it: the prints in their order, with spools and grams. Not the times:
    those move with the clock."""
    seen = [
        [
            str(run.run_id),
            run.place,
            [[line.channel, str(line.spool_id), str(line.reserved_g)] for line in run.lines],
        ]
        for run in plan.runs
        if not run.had_started
    ]

    return sha256(json.dumps(seen).encode()).hexdigest()
