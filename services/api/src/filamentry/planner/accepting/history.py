"""The entries of the history about plans (docs/design/D9.md, "What is written down", Plans)."""

from collections.abc import Collection, Iterable, Mapping
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    NO_UNDO,
    ActivityEvent,
    ActivityOutcome,
    Actor,
    LinkedItem,
    UndoRule,
    Wording,
)
from filamentry.activity.sentences import moment
from filamentry.imports import service as imports
from filamentry.library import service as library
from filamentry.planner.plan_contracts import NewPlan, PlanRun, StoredPlan
from filamentry.spools import service as spools
from filamentry.spools.contracts import ReservationNote

PLAN = "plan"
ACCEPTED = "plan.accepted"
REPLACED = "plan.replaced"
# The entries that ``accepting.undo`` can undo.
UNDOABLE = (ACCEPTED, REPLACED)

# Which plan is accepted: every entry that changes it ends the undo of the one before.
PLAN_VALUE = "planner.plan"
PRINT_STARTED = "print_started"


def not_started_value(plan_id: UUID) -> str:
    """Ends once a print of this plan starts: whoever writes that entry gives it as ``ends_undo``,
    with ``PRINT_STARTED``."""
    return f"planner.plan.not_started:{plan_id}"


def undo_rule(plan_id: UUID, spool_ids: Iterable[UUID]) -> UndoRule:
    """A weight saved on any spool ends it, as another accepted plan does (D5)."""
    return UndoRule(
        possible=True,
        depends_on=(
            PLAN_VALUE,
            not_started_value(plan_id),
            *(spools.anchor_value(spool_id) for spool_id in sorted(spool_ids)),
        ),
    )


def models_of(session: Session, runs: Iterable[PlanRun]) -> list[LinkedItem]:
    """The models of the plates in the order of the plan. One that was deleted has no name."""
    plate_ids = list(dict.fromkeys(run.plate_id for run in runs))
    of_plates = imports.models_of_plates(session, plate_ids) if plate_ids else {}
    model_ids = list(
        dict.fromkeys(of_plates[plate_id] for plate_id in plate_ids if plate_id in of_plates)
    )
    names = {one.id: one.name for one in library.model_summaries(session, model_ids)}

    return [LinkedItem("model", one, names[one]) for one in model_ids if one in names]


def planned(plan: NewPlan) -> list[PlanRun]:
    return [run for run in plan.runs if run.place is not None]


def names(models: list[LinkedItem]) -> Wording:
    return t"{models}" if models else "prints of a deleted model"


def plan_item(plan: StoredPlan) -> LinkedItem:
    when = moment(plan.accepted_at or plan.made_at)

    return LinkedItem(PLAN, plan.plan_id, f"Plan of {when}")


def record(
    session: Session,
    actor: Actor,
    plan: StoredPlan,
    *,
    action: str,
    sentence: Wording,
    detail: Wording | None,
    note: ReservationNote | None = None,
    items: Collection[LinkedItem] = (),
    facts: Mapping[str, Any] | None = None,
    undo: UndoRule = NO_UNDO,
    ends_undo: Mapping[str, str] | None = None,
    outcome: ActivityOutcome = ActivityOutcome.SUCCEEDED,
    changes: Mapping[str, Any] | None = None,
    changes_plan: bool = True,
) -> UUID:
    """One entry, with the reservations in it: those are never entries of their own."""
    note = note or ReservationNote()
    ended = {PLAN_VALUE: CHANGED_SINCE} if changes_plan else {}

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type=PLAN,
            target_id=plan.plan_id,
            sentence=sentence,
            detail=detail,
            items=(*items, *note.items),
            changes={**note.changes, **(changes or {})},
            facts={"plan_id": str(plan.plan_id), "number": plan.number, **(facts or {})},
            undo=undo,
            ends_undo={**ended, **(ends_undo or {})},
            outcome=outcome,
        ),
    )
