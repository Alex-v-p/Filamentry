"""Why a plan is calculated, with the names that its title needs."""

from collections.abc import Mapping
from dataclasses import replace
from typing import Any
from uuid import UUID

from filamentry.planner.contracts import PlannerValues
from filamentry.planner.follow.plan_clock import COMPARES_TWO_CLOCKS, is_on_other_clock
from filamentry.planner.plan_contracts import Cause, CauseCode, DraftKind
from filamentry.planner.problem.build import PlanQuestion
from filamentry.planner.schemas_calculate import CalculationRequest

# A change in the draft that has a title of its own.
_BY_KIND = {
    DraftKind.COPIES: CauseCode.PLATES_CHANGED,
    DraftKind.NEEDED: CauseCode.PLATES_CHANGED,
    DraftKind.AFTER: CauseCode.PLATES_CHANGED,
    DraftKind.FIT_CHECK: CauseCode.PLATES_CHANGED,
    DraftKind.OVERNIGHT: CauseCode.PLATES_CHANGED,
    DraftKind.FILAMENT: CauseCode.PLATES_CHANGED,
    DraftKind.REMOVED: CauseCode.PLATES_CHANGED,
    DraftKind.PRINT_AGAIN: CauseCode.PRINT_AGAIN,
    DraftKind.PIN: CauseCode.PINNED,
    DraftKind.SPOOL: CauseCode.PLATES_CHANGED,
    DraftKind.APPROVAL: CauseCode.PLATES_CHANGED,
    DraftKind.LEFT_OUT: CauseCode.LEFT_OUT,
    DraftKind.DEADLINE: CauseCode.DEADLINE,
    DraftKind.PARTS: CauseCode.PLATES_CHANGED,
    DraftKind.PROJECT_FIRST: CauseCode.PROJECT_FIRST,
}
# These say no more than that something was asked.
_WITHOUT_A_NAME = (CauseCode.CALCULATED_AGAIN, CauseCode.PLATES_CHANGED)


def causes_of(question: PlanQuestion, request: CalculationRequest) -> tuple[Cause, ...]:
    """What was asked first, then whatever else differs from the accepted plan."""
    first, *others = _causes(question, request)

    # Who shows this plan beside the accepted one may not subtract their times.
    if question.accepted is not None and is_on_other_clock(question.accepted, question.source.kind):
        first = replace(first, facts={**first.facts, COMPARES_TWO_CLOCKS: True})

    return (first, *others)


def _causes(question: PlanQuestion, request: CalculationRequest) -> tuple[Cause, ...]:
    asked = Cause(request.cause, _facts(question, request.project_id, request.plate_id))
    found = [*_from_draft(question), *_from_rules(question), *_from_projects(question)]

    if question.accepted is None:
        return (Cause(CauseCode.FIRST_PLAN),)

    if asked.code in _WITHOUT_A_NAME and found:
        return tuple(_without_repeats(found))

    if not asked.facts:
        # The draft knows which plate it is about.
        same = [one for one in found if one.code is asked.code]
        asked = same[0] if same else asked

    return tuple(_without_repeats([asked, *found]))


def _without_repeats(causes: list[Cause]) -> list[Cause]:
    kept: list[Cause] = []

    for cause in causes:
        is_known = any(
            one.code is cause.code and (one.facts == cause.facts or not cause.facts) for one in kept
        )

        if not is_known:
            kept.append(cause)

    return kept


def _facts(
    question: PlanQuestion, project_id: UUID | None, plate_id: UUID | None
) -> dict[str, Any]:
    facts: dict[str, Any] = {}
    project = None if project_id is None else question.book.projects.get(project_id)
    plate = None if plate_id is None else question.book.plates.get(plate_id)

    if project is not None and project.name:
        facts |= {"project_id": str(project_id), "project_name": project.name}

    if plate is not None:
        facts |= {"plate_id": str(plate_id), "plate_name": plate.name}

    return facts


def _from_draft(question: PlanQuestion) -> list[Cause]:
    already = {} if question.accepted is None else question.accepted.draft
    causes: list[Cause] = []

    for name, value in question.wishes.as_stored().items():
        kind = DraftKind(value["kind"])

        # A pin of the accepted plan, or the project that already goes first.
        if already.get(name) == value or _says_nothing_new(question, kind, value):
            continue

        causes.append(Cause(_BY_KIND[kind], _facts_of_change(question, value)))

    return causes


def _says_nothing_new(question: PlanQuestion, kind: DraftKind, value: Mapping[str, Any]) -> bool:
    if kind is not DraftKind.PROJECT_FIRST or question.accepted is None:
        return False

    first = question.accepted.first_project_id

    return bool(value["project_id"] == (None if first is None else str(first)))


def _facts_of_change(question: PlanQuestion, value: Mapping[str, Any]) -> dict[str, Any]:
    run_id = value.get("run_id")
    run = None if run_id is None else question.book.runs.get(UUID(run_id))
    plate_id = value.get("plate_id") or (None if run is None else str(run.plate_id))
    project_id = value.get("project_id") or (
        None if run is None or run.project_id is None else str(run.project_id)
    )
    facts = _facts(
        question,
        None if project_id is None else UUID(project_id),
        None if plate_id is None else UUID(plate_id),
    )

    if run_id is not None:
        facts["run_id"] = run_id

    if value.get("place") is not None:
        facts["place"] = value["place"]

    return facts


def _from_rules(question: PlanQuestion) -> list[Cause]:
    if question.accepted is None:
        return []

    # Nobody saved other rules since. The sample plan was made with others than there are.
    if question.accepted.made_with.settings_version == question.settings_version:
        return []

    before = question.accepted.made_with.settings
    names = _changed_rules(before, question.settings)

    return [Cause(CauseCode.RULES, {"rule": names[0]})] if names else []


def _changed_rules(before: PlannerValues, now: PlannerValues) -> list[str]:
    """By their names on "Hours and rules"."""
    named: list[str] = []

    if (before.weekday_hours, before.weekend_hours) != (now.weekday_hours, now.weekend_hours):
        named.append("New swap hours")

    if before.sleep_hours != now.sleep_hours:
        named.append("New sleep hours")

    if before.prints_may_run_overnight != now.prints_may_run_overnight:
        named.append(
            "Prints may run overnight again"
            if now.prints_may_run_overnight
            else "Prints may not run overnight"
        )

    if before.avoid_night_ends != now.avoid_night_ends:
        named.append(
            "Avoid prints that end at night"
            if now.avoid_night_ends
            else "Prints may end at night again"
        )

    if (before.extra_percent, before.extra_g) != (now.extra_percent, now.extra_g):
        named.append("New spare filament")

    if before.swap_time_s != now.swap_time_s:
        named.append("New time for a swap")

    if before.finish_later_s != now.finish_later_s:
        named.append("Finish later to save a visit")

    if before.fewer_loads != now.fewer_loads:
        named.append("Fewer spools to load")

    if before.avoid_leftovers != now.avoid_leftovers:
        named.append("Avoid small leftovers")

    return named


def _from_projects(question: PlanQuestion) -> list[Cause]:
    """Projects that the accepted plan doesn't know."""
    if question.accepted is None:
        return []

    known = {run.project_id for run in question.accepted.runs}

    return [
        Cause(CauseCode.MODEL_ADDED, _facts(question, project.project_id, None))
        for project in question.book.projects.values()
        if project.project_id not in known
    ]
