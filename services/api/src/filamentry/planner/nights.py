"""Fastest or quieter nights: three plans that only differ in the rules about the night."""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.planner import preferences
from filamentry.planner.calculating.new_plan import (
    About,
    has_a_plan,
    is_same_plan,
    make_plan,
    ran_out_of_time,
)
from filamentry.planner.calculating.subset import check_coverage, subset
from filamentry.planner.engine.calendar import Calendar, to_seconds
from filamentry.planner.engine.types import Budget, PlanResult
from filamentry.planner.explain.changes import no_plan_view
from filamentry.planner.explain.names import PlanNames
from filamentry.planner.explain.plan_views import PlanReader, not_stored
from filamentry.planner.explain.sentences import nights_headline
from filamentry.planner.plan_contracts import (
    Cause,
    CauseCode,
    NewPlan,
    NightChoice,
    NightSwitches,
)
from filamentry.planner.problem.build import PlanQuestion, ask, planner_now
from filamentry.planner.problem.hours import longest_between_nights_s
from filamentry.planner.schemas import SettingsRequest
from filamentry.planner.schemas_calculate import NightPlanView, NightsView
from filamentry.planner.schemas_plan import NightSwitchesView, PlateView, TotalsView


@dataclass(frozen=True)
class NightColumn:
    choice: NightChoice
    question: PlanQuestion

    @property
    def switches(self) -> NightSwitches:
        assert self.question.night_switches is not None  # noqa: S101 - every column has them

        return self.question.night_switches


def ask_all(session: Session, unsaved: SettingsRequest | None, budget: Budget) -> list[NightColumn]:
    """With the other rules, pins and the draft as they are."""
    saved = preferences.get_preferences(session)
    settings = None if unsaved is None else unsaved.to_values(saved)
    now = planner_now(session)

    def column(choice: NightChoice, switches: NightSwitches) -> NightColumn:
        question = ask(session, now, settings=settings, night_switches=switches, budget=budget)

        return NightColumn(choice, subset(question))

    fastest = column(NightChoice.FASTEST, NightSwitches(True, False))
    # Too long for a day: these get their exception by themselves, named, and saved on accepting.
    exceptions = too_long_for_a_day(fastest.question)

    return [
        fastest,
        column(NightChoice.NO_ENDS_AT_NIGHT, NightSwitches(True, True)),
        column(NightChoice.NO_PRINTING_AT_NIGHT, NightSwitches(False, False, exceptions)),
    ]


def too_long_for_a_day(question: PlanQuestion) -> tuple[UUID, ...]:
    """Plates that never fit between two nights, whatever the swap hours are. One that already may
    print at night isn't an exception to make."""
    longest_s = longest_between_nights_s(question.settings)

    return tuple(
        sorted(
            {
                run.plate_id
                for run in question.book.open_runs
                if run.overnight == "as_rules"
                and (duration_s := question.figures[run.run_id].duration_s) is not None
                and duration_s > longest_s
            }
        )
    )


def plates_named(names: PlanNames, plan: NewPlan, plate_ids: Sequence[UUID]) -> list[PlateView]:
    """Each plate once, however many copies it has."""
    found: dict[UUID, PlateView] = {}

    for run in plan.runs:
        if run.plate_id in plate_ids and not run.had_started:
            found.setdefault(run.plate_id, names.plate(run))

    return list(found.values())


def compare(
    session: Session, columns: Sequence[NightColumn], answers: Sequence[PlanResult]
) -> NightsView:
    plans = [
        _column_view(session, column, answer)
        for column, answer in zip(columns, answers, strict=True)
    ]
    off_bed = [None if one.totals is None else one.totals.off_bed_at for one in plans]

    return NightsView(headline=nights_headline(off_bed[0], off_bed[1]), plans=plans)


def _column_view(session: Session, column: NightColumn, answer: PlanResult) -> NightPlanView:
    question = column.question
    check_coverage(question, answer)
    plan = make_plan(session, question, answer, About((Cause(CauseCode.NIGHTS),)))
    shown = not_stored(plan, question.accepted, question.now)
    names = PlanNames(session, plan)
    is_out_of_time = ran_out_of_time(answer)
    has_plan = has_a_plan(answer) and not is_out_of_time
    reader = PlanReader(session, shown, names=names)

    return NightPlanView(
        choice=column.choice,
        switches=NightSwitchesView.model_validate(column.switches),
        is_accepted_plan=has_plan and _is_the_accepted_one(question, plan),
        totals=TotalsView.model_validate(plan.totals) if has_plan else None,
        nights_printing=_nights_printing(question, plan) if has_plan else None,
        exceptions=plates_named(names, plan, column.switches.exception_plate_ids),
        days=reader.days() if has_plan else [],
        rows=reader.rows() if has_plan else [],
        no_plan=None if has_plan or is_out_of_time else no_plan_view(names, question, answer),
        time_was_up=is_out_of_time,
    )


def _is_the_accepted_one(question: PlanQuestion, plan: NewPlan) -> bool:
    """Exactly your plan: the same order, spools and grams, by the same rules for the night. The
    times alone say nothing, because those of the accepted plan follow what really happens."""
    accepted = question.accepted

    if accepted is None or not is_same_plan(question, plan):
        return False

    switches = accepted.night_switches
    settings = accepted.made_with.settings
    rules_then = (
        (settings.prints_may_run_overnight, settings.avoid_night_ends)
        if switches is None
        else (switches.prints_may_run_overnight, switches.avoid_night_ends)
    )
    now = question.night_switches

    return now is not None and rules_then == (now.prints_may_run_overnight, now.avoid_night_ends)


def _nights_printing(question: PlanQuestion, plan: NewPlan) -> int | None:
    """In how many nights something prints. None: not every print has times."""
    planned = [run for run in plan.runs if run.place is not None and not run.had_started]
    spans = [
        (to_seconds(run.starts_at), to_seconds(run.ends_at))
        for run in planned
        if run.starts_at is not None and run.ends_at is not None
    ]

    if len(spans) != len(planned) or not spans:
        return None

    first_day = question.now.date()
    last = max(run.ends_at for run in planned if run.ends_at is not None)
    calendar = Calendar(question.problem.hours, first_day, (last.date() - first_day).days + 2)

    return sum(
        any(begin < night.end and end > night.begin for begin, end in spans)
        for night in calendar.sleeps
    )
