"""The state of a stored plan, beyond storing a proposal and accepting it (``plan_store``).

All of it requires ``plan_store.lock_planner``. Only one plan is accepted and one proposal is open,
so whoever closes one here flushes before the next one takes its place.
"""

from collections.abc import Collection
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from filamentry.planner import plan_store
from filamentry.planner.plan_contracts import NewPlan, PlanState
from filamentry.planner.plan_models import PlanRow, PlanRunRow


def plan_row(session: Session, plan_id: UUID) -> PlanRow:
    return session.get_one(PlanRow, plan_id, populate_existing=True)


def close(session: Session, plan_id: UUID, state: PlanState, at: datetime) -> None:
    row = plan_row(session, plan_id)
    row.state = state
    row.closed_at = at
    session.flush()


def open_again(session: Session, plan_id: UUID, state: PlanState) -> None:
    """An earlier version is the accepted plan again, or one that was turned down is open again."""
    row = plan_row(session, plan_id)
    row.state = state
    row.closed_at = None
    session.flush()


def replace_open_proposal(session: Session, at: datetime) -> None:
    """Its address leads to the newest one. What it planned isn't kept, as in ``plan_store``."""
    row = _open_proposal(session)

    if row is not None:
        close(session, row.id, PlanState.REPLACED, at)
        session.execute(delete(PlanRunRow).where(PlanRunRow.plan_id == row.id))
        session.flush()


def store_and_accept(session: Session, plan: NewPlan, at: datetime) -> UUID:
    """A plan that never was a proposal ("Accept change"). An open proposal stays as it is, and
    then can't be accepted any more because of this one."""
    waiting = _open_proposal(session)

    if waiting is not None:
        # Aside for a moment: ``store_proposal`` would replace it.
        close(session, waiting.id, PlanState.TURNED_DOWN, at)

    plan_id = plan_store.store_proposal(session, plan, at)
    plan_store.mark_accepted(session, plan_id, at)

    if waiting is not None:
        open_again(session, waiting.id, PlanState.PROPOSAL)

    return plan_id


def take_out(session: Session, plan_id: UUID, run_ids: Collection[UUID]) -> bool:
    """These prints leave the plan. False: none of them was in it.

    The one change of a stored plan besides its state: a project that is opened again isn't
    planned, so its prints may not come back with it.
    """
    taken = session.scalars(
        delete(PlanRunRow)
        .where(PlanRunRow.plan_id == plan_id, PlanRunRow.run_id.in_(run_ids))
        .returning(PlanRunRow.id)
    ).all()

    if taken:
        keep(session, plan_id, prints_taken_out=True)

    return bool(taken)


def _open_proposal(session: Session) -> PlanRow | None:
    return session.scalars(
        select(PlanRow)
        .where(PlanRow.state == PlanState.PROPOSAL)
        .execution_options(populate_existing=True)
    ).one_or_none()


# --- What accepting changed besides ---------------------------------------------------------------


def keep(session: Session, plan_id: UUID, **facts: Any) -> None:
    """Adds to what Undo needs of an accepted plan (``PlanRow.before_accepting``)."""
    row = plan_row(session, plan_id)
    row.before_accepting = {**(row.before_accepting or {}), **facts}
    session.flush()


def kept(session: Session, plan_id: UUID) -> dict[str, Any]:
    """Empty for a plan that the sample data loaded: that one has no Undo."""
    return plan_row(session, plan_id).before_accepting or {}
