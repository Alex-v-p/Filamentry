"""What a checked plan can do wrong, and which runs wait for which."""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from filamentry.planner.engine.types import FitGate, GateState, PlanningProblem


class ViolationKind(StrEnum):
    UNKNOWN_RUN = "unknown_run"
    RUN_TWICE = "run_twice"
    RUN_NOT_ACCOUNTED_FOR = "run_not_accounted_for"
    RUN_NOT_READY = "run_not_ready"
    PRINTER_CANNOT_PRINT = "printer_cannot_print"
    WRONG_GRAMS = "wrong_grams"
    WRONG_SPOOL = "wrong_spool"
    SPOOL_SWITCH = "spool_switch"
    SPOOL_OVERBOOKED = "spool_overbooked"
    SPOOL_IN_TWO_PLACES = "spool_in_two_places"
    WRONG_SLOT = "wrong_slot"
    TOO_MUCH_ON_A_SPOOL_IN_USE = "too_much_on_a_spool_in_use"
    PIN_IGNORED = "pin_ignored"
    PROJECT_NOT_FIRST = "project_not_first"
    SLICE_IS_MISSING = "slice_is_missing"  # it is the next print, though another run could go
    TIME_WITHOUT_A_DATE = "time_without_a_date"
    MISSING_TIME = "missing_time"
    WRONG_LENGTH = "wrong_length"
    SPLIT_SWAP = "split_swap"  # taking off and the next start have to be one piece of work
    STARTS_TOO_EARLY = "starts_too_early"
    PRINTER_BUSY = "printer_busy"
    OPERATOR_BUSY = "operator_busy"
    OUTSIDE_OPERATOR_HOURS = "outside_operator_hours"
    OVERNIGHT_RUNNING = "overnight_running"
    OVERNIGHT_SWAP = "overnight_swap"
    DEPENDENCY = "dependency"
    FIT_GATE = "fit_gate"
    HARD_DEADLINE = "hard_deadline"


@dataclass(frozen=True)
class Violation:
    kind: ViolationKind
    subject: str  # the run, spool, printer or deadline it is about


def waiting_pairs(problem: PlanningProblem) -> Iterable[tuple[str, str, ViolationKind]]:
    for dependency in problem.dependencies:
        yield dependency.before, dependency.after, ViolationKind.DEPENDENCY

    for gate in pending_gates(problem):
        for test in gate.tests:
            for dependent in gate.dependents:
                yield test, dependent, ViolationKind.FIT_GATE

    for pin in problem.order_pins:
        for position, earlier in enumerate(pin.run_ids):
            for later in pin.run_ids[position + 1 :]:
                yield earlier, later, ViolationKind.PIN_IGNORED


def pending_gates(problem: PlanningProblem) -> list[FitGate]:
    return [gate for gate in problem.gates if gate.state is GateState.PENDING]
