"""The checker finds what is wrong with a plan. Each case breaks one thing in a valid plan."""

from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from filamentry.planner.engine.checker import ViolationKind, check_plan
from filamentry.planner.engine.solver import plan
from filamentry.planner.engine.types import (
    ActiveRun,
    Deadline,
    Dependency,
    FitGate,
    GateState,
    OrderPin,
    PlannedRun,
    PlanningProblem,
    PlanResult,
    Printer,
    Rules,
    SpoolPin,
    StartPin,
)

from .test_planner_engine_support import CC2, MONDAY_EVENING, local, simple_run, small, spool

HOUR = 3600

type Change = Callable[[PlannedRun], PlannedRun]


def problem_of_two(**changes: object) -> PlanningProblem:
    spools = (spool("one", "Black", "100"), spool("white", "White", "100"))
    runs = (simple_run("a", HOUR), simple_run("b", 12 * HOUR))

    return small(*runs, spools=spools, order_pins=(OrderPin(("a", "b")),), **changes)


def kinds(problem: PlanningProblem, result: PlanResult) -> set[ViolationKind]:
    return {violation.kind for violation in check_plan(problem, result)}


def changed(result: PlanResult, run_id: str, change: Change) -> PlanResult:
    planned = tuple(change(run) if run.run_id == run_id else run for run in result.planned)

    return replace(result, planned=planned)


def moved(run: PlannedRun, **delta: float) -> PlannedRun:
    shift = timedelta(**delta)
    assert run.loading_start_at and run.start_at and run.finish_at
    assert run.removal_start_at and run.removal_end_at

    return replace(
        run,
        loading_start_at=run.loading_start_at + shift,
        start_at=run.start_at + shift,
        finish_at=run.finish_at + shift,
        removal_start_at=run.removal_start_at + shift,
        removal_end_at=run.removal_end_at + shift,
    )


def with_use(run: PlannedRun, **change: object) -> PlannedRun:
    [channel] = run.channels
    use = replace(channel.uses[0], **change)  # type: ignore[arg-type]

    return replace(run, channels=(replace(channel, uses=(use,)),))


def test_a_valid_plan_has_no_violations() -> None:
    problem = problem_of_two()

    assert check_plan(problem, plan(problem)) == ()


@pytest.mark.parametrize(
    ("run_id", "change", "kind"),
    [
        ("a", lambda run: moved(run, hours=-1), ViolationKind.STARTS_TOO_EARLY),
        ("b", lambda run: moved(run, minutes=-1), ViolationKind.PRINTER_BUSY),
        ("b", lambda run: moved(run, hours=5), ViolationKind.OUTSIDE_OPERATOR_HOURS),
        ("b", lambda run: replace(run, finish_at=run.start_at), ViolationKind.WRONG_LENGTH),
        ("b", lambda run: replace(run, start_at=None), ViolationKind.MISSING_TIME),
        ("b", lambda run: replace(run, printer_id="other"), ViolationKind.PRINTER_CANNOT_PRINT),
        ("b", lambda run: replace(run, position=0), ViolationKind.PIN_IGNORED),
        ("b", lambda run: with_use(run, spool_id="white"), ViolationKind.WRONG_SPOOL),
        ("b", lambda run: with_use(run, slot=2), ViolationKind.WRONG_SLOT),
        ("b", lambda run: with_use(run, reserved_g=Decimal(5)), ViolationKind.WRONG_GRAMS),
        ("b", lambda run: replace(run, channels=()), ViolationKind.WRONG_GRAMS),
        ("b", lambda run: replace(run, run_id="x"), ViolationKind.UNKNOWN_RUN),
        ("b", lambda run: replace(run, run_id="a"), ViolationKind.RUN_TWICE),
        ("b", lambda run: replace(run, run_id="a"), ViolationKind.RUN_NOT_ACCOUNTED_FOR),
    ],
)
def test_a_broken_plan_is_named(run_id: str, change: Change, kind: ViolationKind) -> None:
    problem = problem_of_two()

    assert kind in kinds(problem, changed(plan(problem), run_id, change))


@pytest.mark.parametrize(
    ("rule", "kind"),
    [
        ({"rules": Rules(no_overnight_running=True)}, ViolationKind.OVERNIGHT_RUNNING),
        ({"dependencies": (Dependency("b", "a"),)}, ViolationKind.DEPENDENCY),
        ({"gates": (FitGate("g", "G", ("b",), ("a",)),)}, ViolationKind.FIT_GATE),
        ({"gates": (FitGate("g", "G", ("a",), ("b",), review_s=60),)}, ViolationKind.FIT_GATE),
        (
            {"gates": (FitGate("g", "G", ("a",), ("b",), state=GateState.FAILED),)},
            ViolationKind.RUN_NOT_READY,
        ),
        ({"spool_pins": (SpoolPin("a", 1, "white"),)}, ViolationKind.PIN_IGNORED),
        (
            {"start_pins": (StartPin("a", MONDAY_EVENING + timedelta(minutes=5)),)},
            ViolationKind.PIN_IGNORED,
        ),
        (
            {"deadlines": (Deadline("d", "D", ("b",), local("2026-01-12 22:00"), hard=True),)},
            ViolationKind.HARD_DEADLINE,
        ),
        (
            {"spools": (spool("one", "Black", "20"), spool("white", "White", "100"))},
            ViolationKind.SPOOL_OVERBOOKED,
        ),
        ({"active": (ActiveRun("now", "cc2", MONDAY_EVENING),)}, ViolationKind.MISSING_TIME),
    ],
)
def test_a_plan_made_without_a_rule_breaks_it(rule: dict[str, object], kind: ViolationKind) -> None:
    problem = problem_of_two()

    assert kind in kinds(replace(problem, **rule), plan(problem))  # type: ignore[arg-type]


def test_one_spool_and_one_pair_of_hands_for_two_printers() -> None:
    problem = small(
        simple_run("a", HOUR), simple_run("b", HOUR), printers=(CC2, Printer("two", "Two", 1))
    )
    one_printer = plan(replace(problem, printers=(CC2,)))
    first, second = one_printer.planned
    assert first.start_at and second.start_at

    beside = replace(moved(second, seconds=-(HOUR + 900)), printer_id="two", loads=first.loads)
    found = kinds(problem, replace(one_printer, planned=(first, beside)))

    assert {ViolationKind.SPOOL_IN_TWO_PLACES, ViolationKind.OPERATOR_BUSY} <= found
