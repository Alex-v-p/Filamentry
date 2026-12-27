"""Undo after accepting: the plan before it with its reservations, the draft and the rules.

``undoing.py`` calls these for the entries of an accepted plan, before it locks anything itself:
the planner's lock goes first. Undoing the undo accepts the same plan again, under its own number.
"""

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, fields, replace
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    OWNER,
    ActivityEntry,
    ActivityEvent,
    Actor,
    LinkedItem,
)
from filamentry.activity.sentences import amount, change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.core.quantities import format_decimal
from filamentry.planner import draft, plan_store
from filamentry.planner.accepting import history, holding, plan_rows, rules
from filamentry.planner.accepting.applying import apply, hold_all, move_reservations
from filamentry.planner.builds.stored import FINISHED, OPEN
from filamentry.planner.contracts import PlannerUndo
from filamentry.planner.models import ProjectRow
from filamentry.planner.plan_contracts import (
    ChangedInput,
    NewPlan,
    PlanRun,
    PlanState,
    StoredPlan,
)
from filamentry.planner.plan_models import DraftRow
from filamentry.planner.problem import basis
from filamentry.spools import service as spools
from filamentry.spools.contracts import ReservationLine, ReservationNote

SPOOL_IN_USE = "spool_in_use"


@dataclass(frozen=True)
class _Step:
    root: ActivityEntry  # the entry about accepting that the chain of undos started with
    undone: ActivityEntry  # what is undone now: that entry, or an undo
    is_undo: bool  # False: putting back
    plan: StoredPlan


@dataclass(frozen=True)
class _Done:
    detail: str
    changes: dict[str, Any]
    # For undoing this undo: what it left, and the stock number of every spool then.
    facts: dict[str, Any]
    items: tuple[LinkedItem, ...]


def is_about_a_plan(session: Session, event_id: UUID) -> bool:
    """Whether this entry, or the one that a chain of undos started with, accepted a plan."""
    root, _ = _root_of(session, activity.get_event(session, event_id))

    return root.action in history.UNDOABLE


def preview_undo_accepting(session: Session, event_id: UUID) -> PlannerUndo:
    """The undo itself, taken back again: so it can't say something else than the undo."""
    savepoint = session.begin_nested()

    try:
        _, done = _do(session, OWNER, event_id)
    finally:
        savepoint.rollback()

    return PlannerUndo(event_id=None, changes=done.changes, detail=done.detail)


def undo_accepting(session: Session, actor: Actor, event_id: UUID) -> PlannerUndo:
    """Refused once a print of it started, a weight was saved, another plan was accepted, or a
    spool that it would reserve on came in use."""
    # A refusal can come after the draft was put back, so all of it is one step.
    with session.begin_nested():
        step, done = _do(session, actor, event_id)

    models = history.models_of(session, history.planned(step.plan))
    what = history.names(models)
    words = activity.undo_text(session, event_id, thing=t"the plan for {what}", change=done.detail)
    recorded = activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="plan.undone" if step.is_undo else "plan.put_back",
            target_type=history.PLAN,
            target_id=step.plan.plan_id,
            sentence=words.sentence,
            detail=words.detail,
            changes=done.changes,
            facts=done.facts,
            items=done.items,
            undoes_event_id=event_id,
        ),
    )

    return PlannerUndo(event_id=recorded, changes=done.changes, detail=done.detail)


# --- What it is about -----------------------------------------------------------------------------


def _root_of(session: Session, entry: ActivityEntry) -> tuple[ActivityEntry, bool]:
    """The first entry of the chain, and whether undoing ``entry`` undoes that one."""
    is_undo = True

    while entry.undoes_event_id is not None:
        entry = activity.get_event(session, entry.undoes_event_id)
        is_undo = not is_undo

    return entry, is_undo


def _do(session: Session, actor: Actor, event_id: UUID) -> tuple[_Step, _Done]:
    plan_store.lock_planner(session)
    undone = activity.require_undoable(session, event_id)
    root, is_undo = _root_of(session, undone)

    if root.action not in history.UNDOABLE or root.target_id is None:
        raise ConflictError("This can't be undone here.", code="not_undone_here")

    plan = plan_store.read_plan(session, root.target_id)

    if plan is None:
        raise _refusal(CHANGED_SINCE)

    step = _Step(root, undone, is_undo, plan)
    kept = plan_rows.kept(session, plan.plan_id)
    comes_back = {line.planned_run_id for line in holding.read_lines(kept.get("held", ()))}
    # Also locks the planned prints, so that none of them starts halfway. Only then it is sure that
    # none has started.
    hold_all(session, plan, also_runs=comes_back)
    _refuse_when_started(session, plan)

    before_g = holding.total_g(_held_now(session))
    facts, items = (_take_back if is_undo else _put_back)(session, actor, step)
    after_g = holding.total_g(_held_now(session))
    is_sample_gone = facts.pop("is_sample_gone", False)
    detail = f"Reserved {amount(before_g)} to {amount(after_g)}."

    if is_sample_gone:
        detail = f"No plan is accepted then. The sample plan was removed. {detail}"

    done = _Done(
        detail=detail,
        changes={"reserved_g": change(format_decimal(before_g), format_decimal(after_g), "g")},
        facts={**facts, "stock_after": holding.stored_revisions(session)},
        items=items,
    )

    return step, done


def _held_now(session: Session) -> list[ReservationLine]:
    return [line for lines in holding.held_without_a_print(session).values() for line in lines]


# --- Undoing --------------------------------------------------------------------------------------


def _take_back(
    session: Session, actor: Actor, step: _Step
) -> tuple[dict[str, Any], tuple[LinkedItem, ...]]:
    plan = step.plan
    kept = plan_rows.kept(session, plan.plan_id)

    if plan.state is not PlanState.ACCEPTED or kept.get("prints_taken_out"):
        raise _refusal(CHANGED_SINCE)

    replaced = step.root.facts["replaces"]
    earlier = None if replaced is None else plan_store.read_plan(session, UUID(replaced))
    is_sample_gone = replaced is not None and earlier is None
    lines = [] if is_sample_gone else holding.read_lines(kept["held"])
    waiting = {line.planned_run_id for line in lines}
    _refuse_when_closed(session, _projects_in_draft(plan, earlier))
    _refuse_when_stopped(session, _projects_of(_of_both(plan, earlier, waiting)))
    nothing_changed = (
        replaced is None and basis.basis_now(session).fingerprint == kept["basis_after"]
    )
    # Before the draft goes back: that takes away the prints that this plan added, and what they
    # hold can only be found through them.
    held_runs = holding.held_without_a_print(session).keys()

    # Backwards: accepting stored the draft first and the rules on top of it.
    rules.put_back(session, actor, plan, kept["rules"])

    if plan.draft:
        draft.put_back(session, kept["draft"], kept["from_the_draft"])

    # Only now, because a plan with fewer copies had taken the other prints away.
    _refuse_when_gone(session, waiting)
    note = _move(
        session, actor, plan, held_runs, lines, holding.read_revisions(kept["stock_after"])
    )
    plan_rows.close(session, plan.plan_id, PlanState.UNDONE, utc_now())
    facts: dict[str, Any] = {"accepted": None, "proposal": None, "is_sample_gone": is_sample_gone}

    if earlier is not None:
        plan_rows.open_again(session, earlier.plan_id, PlanState.ACCEPTED)
        facts["accepted"] = str(earlier.plan_id)
    elif replaced is None:
        proposal_id = _propose_again(session, plan, still_holds=nothing_changed)
        facts["proposal"] = None if proposal_id is None else str(proposal_id)

    # Putting it back is accepting it again, so everything must still be as this leaves it.
    facts["basis"] = basis.basis_now(session).fingerprint
    items = tuple(history.plan_item(one) for one in (plan, earlier) if one is not None)

    return facts, (*items, *note.items)


def _propose_again(session: Session, plan: StoredPlan, *, still_holds: bool) -> UUID | None:
    """There was no plan before it, so it is open again. The undone one keeps its number, so this
    is a copy. None: a newer proposal is there already.

    ``still_holds``: nothing changed since it was accepted, so it can be accepted once more.
    Otherwise it still says what it was made from, and Accept asks to calculate it again.
    """
    if plan_store.open_proposal(session) is not None:
        return None

    copy = NewPlan(**{one.name: getattr(plan, one.name) for one in fields(NewPlan)})

    if still_holds:
        draft_version = session.scalar(select(DraftRow.version)) or copy.draft_version
        copy = replace(copy, basis=basis.basis_now(session), draft_version=draft_version)

    return plan_store.store_proposal(session, copy, utc_now())


def _move(
    session: Session,
    actor: Actor,
    plan: StoredPlan,
    held_runs: Collection[UUID],
    lines: Sequence[ReservationLine],
    unchanged_since: Mapping[UUID, int],
) -> ReservationNote:
    """What the plan holds goes, and what was held before comes back."""
    printed = holding.started_runs(session, {line.planned_run_id for line in lines})
    back = [line for line in lines if line.planned_run_id not in printed]

    try:
        return move_reservations(
            session,
            actor,
            release={*held_runs, *(line.planned_run_id for line in back)},
            reserve=back,
            models=history.models_of(session, history.planned(plan)),
            unchanged_since=unchanged_since,
        )
    except ConflictError as refusal:
        raise _too_late(session, refusal) from refusal


# --- Putting back ---------------------------------------------------------------------------------


def _put_back(
    session: Session, actor: Actor, step: _Step
) -> tuple[dict[str, Any], tuple[LinkedItem, ...]]:
    plan = step.plan
    left = step.undone.facts
    accepted = plan_store.accepted_plan(session)
    accepted_id = None if accepted is None else str(accepted.plan_id)

    if plan.state is not PlanState.UNDONE or accepted_id != left["accepted"]:
        raise _refusal(CHANGED_SINCE)

    if left["basis"] != basis.basis_now(session).fingerprint:
        raise _refusal(CHANGED_SINCE)

    # The basis knows no clock. The rest of this answer is about when the plan was calculated.
    if ChangedInput.FIRST_START_PASSED in basis.changed_since(session, plan):
        raise _refusal(CHANGED_SINCE)

    # ``apply`` makes the prints that the undo took away, and refuses when one is missing then.
    _refuse_when_closed(session, _projects_in_draft(plan))
    _refuse_when_stopped(session, _projects_of(history.planned(plan)))

    try:
        applied = apply(
            session,
            actor,
            plan,
            models=history.models_of(session, history.planned(plan)),
            unchanged_since=holding.read_revisions(left["stock_after"]),
        )
    except ConflictError as refusal:
        raise _too_late(session, refusal) from refusal

    now = utc_now()
    proposal = plan_store.open_proposal(session)

    if proposal is not None and str(proposal.plan_id) == left["proposal"]:
        plan_rows.replace_open_proposal(session, now)

    if accepted is not None:
        plan_rows.close(session, accepted.plan_id, PlanState.REPLACED, now)

    plan_rows.open_again(session, plan.plan_id, PlanState.ACCEPTED)
    plan_rows.keep(session, plan.plan_id, **applied.before)

    if accepted is None:
        fingerprint = basis.basis_now(session).fingerprint
        plan_rows.keep(session, plan.plan_id, basis_after=fingerprint)

    items = tuple(history.plan_item(one) for one in (plan, accepted) if one is not None)

    return {}, (*items, *applied.note.items)


# --- Refusing -------------------------------------------------------------------------------------


def _refusal(reason: str, detail: str = "The plan changed since.", **context: Any) -> ConflictError:
    return ConflictError(detail, code="cannot_be_undone", context={"reason": reason, **context})


def _refuse_when_started(session: Session, plan: StoredPlan) -> None:
    waited = {run.run_id for run in history.planned(plan) if not run.had_started}

    if holding.started_runs(session, waited):
        raise _refusal(history.PRINT_STARTED, "A print of this plan has started.")


def _projects_of(runs: Iterable[PlanRun]) -> set[UUID]:
    return {run.project_id for run in runs if run.project_id is not None}


def _of_both(
    plan: StoredPlan, earlier: StoredPlan | None, run_ids: Collection[UUID]
) -> list[PlanRun]:
    runs = [*plan.runs, *(earlier.runs if earlier else ())]

    return [run for run in runs if run.run_id in run_ids]


def _projects_in_draft(plan: StoredPlan, earlier: StoredPlan | None = None) -> set[UUID]:
    """Those that the choices of this plan are about, which undoing it takes back."""
    run_ids = {UUID(one["run_id"]) for one in plan.draft.values() if one.get("run_id")}
    named = {UUID(one["project_id"]) for one in plan.draft.values() if one.get("project_id")}

    return named | _projects_of(_of_both(plan, earlier, run_ids))


def _refuse_when_closed(session: Session, project_ids: Collection[UUID]) -> None:
    """A finished project keeps its choices, as a stopped one does."""
    _refuse_unless(session, project_ids, (OPEN,))


def _refuse_when_stopped(session: Session, project_ids: Collection[UUID]) -> None:
    """A project that was stopped, or left the planning list, can't be planned again. A finished
    one can still have an optional plate in its plan."""
    _refuse_unless(session, project_ids, (OPEN, FINISHED))


def _refuse_unless(
    session: Session, project_ids: Collection[UUID], states: Collection[str]
) -> None:
    found = session.scalar(
        select(func.count())
        .select_from(ProjectRow)
        .where(ProjectRow.id.in_(project_ids), ProjectRow.state.in_(states))
    )

    if found != len(project_ids):
        raise _refusal(CHANGED_SINCE)


def _refuse_when_gone(session: Session, run_ids: Collection[UUID]) -> None:
    if holding.without_a_record(session, run_ids):
        raise _refusal(CHANGED_SINCE)


def _too_late(session: Session, refusal: ConflictError) -> ConflictError:
    """A refusal of the reservations, in the words of Undo."""
    short_ids = {UUID(one["spool_id"]) for one in refusal.context.get("shortfalls", [])}
    stock = spools.stock_for_plan(session, planned_runs=())
    in_use = [
        spool_id
        for spool_id in short_ids
        if spool_id in stock and stock[spool_id].why_not_new is spools.WhyNotNew.IN_USE
    ]

    if not in_use:
        return _refusal(CHANGED_SINCE)

    [spool, *_] = spools.list_stock(session, sorted(in_use))

    return _refusal(
        SPOOL_IN_USE,
        f"{spool.label} is in use now.",
        spool_id=str(spool.spool_id),
        label=spool.label,
    )
