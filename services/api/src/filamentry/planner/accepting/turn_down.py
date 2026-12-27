"""Keeping the plan there is ("Keep my plan"): the proposal becomes an earlier version."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import ActivityOutcome, Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.planner import plan_store
from filamentry.planner.accepting import history, plan_rows
from filamentry.planner.plan_contracts import PlanRefusal, PlanState


def turn_down(session: Session, actor: Actor, plan_id: UUID, *, seen_basis: str) -> None:
    """The draft stays as it is. Refused without an accepted plan: then it just stays open."""
    plan_store.lock_planner(session)
    plan = plan_store.read_plan(session, plan_id)

    if plan is None:
        raise NotFoundError("This plan does not exist.")

    if plan.state is PlanState.TURNED_DOWN:
        return

    if plan.state is not PlanState.PROPOSAL or plan.basis.fingerprint != seen_basis:
        raise ConflictError("This plan was replaced or decided already.", code=PlanRefusal.NOT_OPEN)

    if plan_store.accepted_plan(session) is None:
        raise ConflictError(
            "There is no other plan to keep. This one stays open.",
            code=PlanRefusal.NO_ACCEPTED_PLAN,
        )

    plan_rows.close(session, plan_id, PlanState.TURNED_DOWN, utc_now())
    models = history.models_of(session, plan.runs)
    what = history.names(models)
    history.record(
        session,
        actor,
        plan,
        action="plan.turned_down",
        sentence=t"Turned down a plan for {what}",
        detail="Your plan stays.",
        items=(*models, history.plan_item(plan)),
        outcome=ActivityOutcome.REJECTED,
        changes_plan=False,
    )
