"""Accepting a plan: everything in one step, or nothing at all.

The order of the steps and of the locks is in docs/architecture/README.md, "Plans".
"""

from collections.abc import Sequence
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import CHANGED_SINCE, NO_UNDO, Actor
from filamentry.activity.sentences import moment
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.planner import fit_checks, plan_store
from filamentry.planner.accepting import history, plan_rows
from filamentry.planner.accepting.applying import Applied, apply, hold_all, refuse_changed
from filamentry.planner.builds import pieces
from filamentry.planner.builds.finishing import settle_projects
from filamentry.planner.builds.stored import lock_projects, require_open
from filamentry.planner.calculating.previews import plan_of_offer
from filamentry.planner.plan_contracts import (
    AcceptedPlan,
    NewPlan,
    PlanRefusal,
    PlanState,
    PrintedBefore,
    StoredPlan,
)
from filamentry.planner.preferences import setting_value_name
from filamentry.planner.problem import basis
from filamentry.planner.schemas_builds import FitAnswers


def accept(
    session: Session,
    actor: Actor,
    plan_id: UUID,
    *,
    seen_basis: str,
    printed_before: Sequence[PrintedBefore] = (),
    feasible_only: bool = False,
) -> AcceptedPlan:
    """Stores the draft in the projects, reserves the filament and gives the plan its number.

    Accepting it again changes nothing. A ConflictError has a code of ``PlanRefusal``.
    """
    plan_store.lock_planner(session)
    plan = plan_store.read_plan(session, plan_id)

    if plan is None:
        raise NotFoundError("This plan does not exist.")

    if plan.state is PlanState.ACCEPTED:
        return _accepted_before(session, plan)

    previous = plan_store.accepted_plan(session)
    _refuse_decided(plan, previous)
    revisions = hold_all(session, plan)
    _refuse_if_changed(session, plan, previous, seen_basis)
    _refuse_without_plates(plan)
    if feasible_only:
        # A quick schedule leaves any unmentioned older pieces available for later.
        _check_subset(plan)
        if printed_before:
            projects = {run.project_id for run in plan.runs if run.project_id is not None}
            take_selected_pieces(session, projects, printed_before)
    else:
        _take_printed_before(session, plan, printed_before)

    models = history.models_of(session, history.planned(plan))
    applied = apply(session, actor, plan, models=models, revisions=revisions)
    now = utc_now()

    if plan.state is PlanState.TURNED_DOWN:
        plan_rows.replace_open_proposal(session, now)
        plan_rows.open_again(session, plan_id, PlanState.PROPOSAL)

    plan_store.mark_accepted(session, plan_id, now)

    return _record(session, actor, plan_id, previous, applied)


def accept_change(
    session: Session, actor: Actor, offer: str, *, fit: FitAnswers | None = None
) -> AcceptedPlan:
    """The plan that a preview showed, made and accepted in one step. ``plan_changed`` when
    anything differs from what the preview was made from."""
    # Before the lock, because it calculates the plan again, which can take 10 s.
    plan = plan_of_offer(session, offer)
    plan_store.lock_planner(session)
    previous = plan_store.accepted_plan(session)
    _refuse_without_plates(plan)
    revisions = hold_all(session, plan)

    if basis.basis_now(session).fingerprint != plan.basis.fingerprint:
        raise refuse_changed([], {})

    # An offer has no place for the answers, so a first build goes through its proposal.
    _take_printed_before(session, plan, ())

    if fit is not None:
        # After the comparison: the preview was made while these answers weren't saved.
        fit_checks.save_answers(session, actor, fit)

    models = history.models_of(session, history.planned(plan))
    applied = apply(session, actor, plan, models=models, revisions=revisions)
    plan_id = plan_rows.store_and_accept(session, plan, utc_now())

    return _record(session, actor, plan_id, previous, applied, saved_fit=fit is not None)


# --- Refusing -------------------------------------------------------------------------------------


def _refuse_decided(plan: StoredPlan, previous: StoredPlan | None) -> None:
    accepted_id = None if previous is None else previous.plan_id

    if accepted_id is not None and accepted_id != plan.previous_plan_id:
        raise ConflictError(
            "Your plan was changed on another device.", code=PlanRefusal.ACCEPTED_ELSEWHERE
        )

    # "Accept change" is also there for a plan that was turned down, while nothing changed since.
    if plan.state not in (PlanState.PROPOSAL, PlanState.TURNED_DOWN):
        raise ConflictError("This plan was replaced or decided already.", code=PlanRefusal.NOT_OPEN)


def _refuse_if_changed(
    session: Session, plan: StoredPlan, previous: StoredPlan | None, seen_basis: str
) -> None:
    changed = basis.changed_since(session, plan)
    is_plan_gone = previous is None and plan.previous_plan_id is not None

    if changed or is_plan_gone or seen_basis != plan.basis.fingerprint:
        raise refuse_changed(changed, {})


def _refuse_without_plates(plan: NewPlan) -> None:
    if all(run.had_started for run in history.planned(plan)):
        raise ConflictError(
            "Nothing in this plan can be printed yet.", code=PlanRefusal.NOTHING_PLANNED
        )


def _check_subset(plan: NewPlan) -> None:
    """A proposal can predate quick scheduling. Never reserve a placeholder from one."""
    for run in history.planned(plan):
        if run.had_started:
            continue

        if (
            run.is_placeholder
            or run.duration_s is None
            or run.starts_at is None
            or not run.lines
            or any(
                line.spool_id is None or line.estimate_g is None or line.reserved_g is None
                for line in run.lines
            )
        ):
            raise ConflictError(
                "A plate still needs figures or a spool. Calculate again.",
                code=PlanRefusal.PLAN_CHANGED,
            )


def take_selected_pieces(
    session: Session, project_ids: set[UUID], answers: Sequence[PrintedBefore]
) -> None:
    """Keep the per-revision choices separate from the legacy whole-build answer."""
    plan_store.lock_planner(session)
    selected = {(one.project_id, one.revision_id): one for one in answers}
    projects = lock_projects(session, project_ids & {one.project_id for one in answers})
    questions = pieces.printed_before(session, list(projects))
    available = {(q.project_id, q.revision_id): q for q in questions}
    if len(selected) != len(answers) or any(
        key not in available or (answer.use_them and available[key].pieces < answer.offered)
        for key, answer in selected.items()
    ):
        raise pieces.pieces_taken(questions)

    for key in sorted(selected, key=lambda k: not available[k].is_in_use):
        answer = selected[key]
        project = projects[answer.project_id]
        require_open(project)
        pieces.answer_printed_before(session, project, answer.revision_id, use_them=answer.use_them)

    settle_projects(session, projects)


def _take_printed_before(session: Session, plan: NewPlan, answers: Sequence[PrintedBefore]) -> None:
    """The first build of a model asks once whether older pieces count. Nothing is assumed."""
    project_ids = sorted({run.project_id for run in plan.runs if run.project_id is not None})
    answered = {(one.project_id, one.revision_id) for one in answers}
    open_questions = [
        one
        for one in pieces.printed_before(session, project_ids)
        if (one.project_id, one.revision_id) not in answered
    ]

    if open_questions:
        raise ConflictError(
            "Say first whether the pieces you printed before count.",
            code=PlanRefusal.PIECES_NOT_ANSWERED,
            context={"questions": [one.model_dump(mode="json") for one in open_questions]},
        )

    if answers:
        pieces.take_printed_before(session, answers)


# --- Writing it down ------------------------------------------------------------------------------


def _accepted_before(session: Session, plan: StoredPlan) -> AcceptedPlan:
    return _answer(plan, plan_rows.kept(session, plan.plan_id), event_id=None)


def _answer(plan: StoredPlan, before: dict[str, Any], event_id: UUID | None) -> AcceptedPlan:
    assert plan.number is not None  # noqa: S101 - an accepted plan has one

    return AcceptedPlan(
        plan_id=plan.plan_id,
        number=plan.number,
        was_accepted=event_id is None,
        event_id=event_id,
        reserved_g=Decimal(before.get("reserved_g", plan.totals.reserved_g)),
        spools=before.get("spools", _spools_of(plan)),
    )


def _spools_of(plan: StoredPlan) -> int:
    """For a plan that the sample data loaded, which has nothing kept."""
    return len({line.spool_id for run in plan.runs for line in run.lines if line.reserved_g})


def _record(
    session: Session,
    actor: Actor,
    plan_id: UUID,
    previous: StoredPlan | None,
    applied: Applied,
    *,
    saved_fit: bool = False,
) -> AcceptedPlan:
    plan = plan_store.read_plan(session, plan_id)
    assert plan is not None  # noqa: S101 - it was accepted just now
    models = history.models_of(session, history.planned(plan))
    what = history.names(models)
    reserved = applied.note.detail

    if previous is None:
        sentence, detail = t"Accepted the plan for {what}", reserved
    else:
        replaces = t"Replaces the plan of {moment(previous.accepted_at or previous.made_at)}."
        sentence = t"Accepted a new plan for {what}"
        detail = replaces if reserved is None else t"{replaces} {reserved}"

    spool_ids = [UUID(one) for one in applied.before["stock_after"]]
    event_id = history.record(
        session,
        actor,
        plan,
        action="plan.accepted" if previous is None else "plan.replaced",
        sentence=sentence,
        detail=detail,
        note=applied.note,
        items=(*models, *(history.plan_item(one) for one in (plan, previous) if one is not None)),
        facts={
            "reserved_g": applied.before["reserved_g"],
            "replaces": None if previous is None else str(previous.plan_id),
        },
        # The answers about a fit are in the library too, and nothing can take them back yet.
        undo=NO_UNDO if saved_fit else history.undo_rule(plan_id, spool_ids),
        ends_undo={setting_value_name(name): CHANGED_SINCE for name in applied.changed_switches},
    )
    plan_rows.keep(session, plan_id, **applied.before)

    if previous is None:
        # Undo opens the proposal again, and only then this says whether that still holds.
        plan_rows.keep(session, plan_id, basis_after=basis.basis_now(session).fingerprint)

    return _answer(plan, applied.before, event_id)
