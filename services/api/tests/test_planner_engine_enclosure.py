"""Part 3 of the acceptance tests: exact planner values for the twelve-plate enclosure."""

import csv
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from filamentry.planner.engine.checker import check_plan
from filamentry.planner.engine.material import AllocationSearch, to_grams
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.reserve import reserve_grams
from filamentry.planner.engine.solver import plan
from filamentry.planner.engine.types import (
    BlockerKind,
    Budget,
    CompletedRun,
    GateState,
    Level,
    PlanningProblem,
    PlanStatus,
    ProposalKind,
    ReservePolicy,
    Rules,
    WinReasonKind,
)

from .test_planner_engine_support import (
    ALL_PLATES,
    MAIN_PLATES,
    PLATES,
    SPOOLS,
    enclosure,
    enclosure_spools,
    finish_text,
    grams,
    local,
    local_text,
    outcome_of,
    planned_ids,
    run_of,
    simple_run,
    small,
    spool,
    spool_of,
)

TWO_WHITES = (
    *enclosure_spools()[:4],
    spool("White 1", "White", "292"),
    spool("White 2", "White", "292"),
)


def allocation_count(problem: PlanningProblem) -> int:
    prepared = Prepared(problem)
    needs = prepared.needs(prepared.runs)
    search = AllocationSearch(needs, prepared.capacities, Meter(100_000))

    count = sum(1 for _ in search.solutions(10_000))
    assert search.complete

    return count


def after_failure_of_06() -> PlanningProblem:
    """01 and 05 finished on Black A at their estimate; 06 failed and took 44 g of Black B."""
    problem = enclosure()
    left = {"Black A": Decimal("37.32"), "Black B": Decimal(114)}
    runs = tuple(run for run in problem.runs if run.id not in {"01", "05"})
    done = (CompletedRun("01"), CompletedRun("05"))

    return replace(
        problem,
        runs=runs,
        completed=done,
        spools=tuple(
            replace(item, available_g=left.get(item.id, item.available_g))
            for item in problem.spools
        ),
    )


def test_the_figures_are_those_of_the_handover(handover_fixtures: Path) -> None:
    with (handover_fixtures / "plates.csv").open() as file:
        plates = list(csv.DictReader(file))

    with (handover_fixtures / "spools.csv").open() as file:
        spools = list(csv.DictReader(file))

    assert [(r["plate"], r["colour"], r["estimate_g"], int(r["duration_s"])) for r in plates] == [
        (plate, colour, estimate, seconds) for plate, _, colour, estimate, seconds in PLATES
    ]
    assert [reserve_grams(Decimal(row["estimate_g"])) for row in plates] == [
        Decimal(row["reserve_g"]) for row in plates
    ]
    assert [(row["spool"], row["colour"], row["net_g"]) for row in spools] == list(SPOOLS)


# --- Material ------------------------------------------------------------------------------------


def test_eleven_plates_fit_in_22_ways_and_leave_19_g_white() -> None:
    result = plan(enclosure())
    outcomes = {item.spool_id: item for item in result.spools}
    black = [item for name, item in outcomes.items() if name != "White"]

    assert allocation_count(enclosure()) == 22
    assert result.status is PlanStatus.OPTIMAL
    assert sum(item.reserved_g for item in black) == 644
    assert sum(item.available_g for item in black) == 690
    assert (outcomes["White"].reserved_g, outcomes["White"].free_g) == grams(565, 19)
    assert result.totals.reserved_g == 1209


def test_plate_12_is_16_g_short_on_white() -> None:
    result = plan(enclosure(ALL_PLATES))
    [blocker] = result.blockers
    [left_out] = result.unplaced

    assert result.status is PlanStatus.INFEASIBLE
    assert (blocker.kind, blocker.run_ids) == (BlockerKind.SPOOL_CAPACITY, ("12",))
    assert blocker.spool_id == "White"
    assert (blocker.needed_g, blocker.available_g, blocker.short_g) == grams(600, 584, 16)
    assert (left_out.run_id, left_out.shortfalls[0].short_g) == ("12", Decimal(16))
    assert planned_ids(result) == set(MAIN_PLATES)


def test_only_plate_12_can_change_colour_and_only_in_one_way() -> None:
    result = plan(enclosure(ALL_PLATES))
    colours = [item for item in result.proposals if item.kind is ProposalKind.OTHER_COLOUR]

    assert [(item.run_ids, item.colour) for item in colours] == [(("12",), "Black")]
    assert colours[0].needs_approval
    assert colours[0].needs_new_slice
    # Another colour prints with other grams, so nobody can say yet whether it fits.
    assert colours[0].outcome is None

    problem = enclosure(ALL_PLATES)
    in_black = replace(simple_run("12", 14527, grams="29.10"), optional=True)
    recoloured = replace(problem, runs=(*problem.runs[:-1], in_black))
    solved = plan(recoloured)

    assert allocation_count(recoloured) == 1
    assert {plate: spool_of(solved, plate) for plate in ("06", "12", "11", "01", "05", "10")} == {
        "06": "Black A",
        "12": "Black A",
        "11": "Black B",
        "01": "Black C",
        "05": "Black C",
        "10": "Black D",
    }


def test_the_frame_is_22_g_too_much_for_either_half_spool() -> None:
    result = plan(enclosure(spools=TWO_WHITES))
    [blocker] = result.blockers
    [left_out] = result.unplaced

    assert blocker.run_ids == ("04",)
    assert (blocker.needed_g, blocker.available_g, blocker.short_g) == grams(314, 292, 22)
    assert {(item.spool_id, item.short_g) for item in left_out.shortfalls} == {
        ("White 1", Decimal(22)),
        ("White 2", Decimal(22)),
    }
    assert planned_ids(result) == set(MAIN_PLATES) - {"04"}


def test_the_retry_of_06_is_36_g_short_on_black_b() -> None:
    problem = after_failure_of_06()
    result = plan(problem)
    [blocker] = result.blockers

    assert result.status is PlanStatus.INFEASIBLE
    assert (blocker.run_ids, blocker.spool_id) == (("06",), "Black B")
    assert (blocker.needed_g, blocker.available_g, blocker.short_g) == grams(150, 114, 36)
    assert {"10", "11"} <= planned_ids(result)
    assert check_plan(problem, result) == ()


def test_the_margin_counts_per_channel() -> None:
    assert reserve_grams(Decimal(15)) == 20
    assert reserve_grams(Decimal(5)) == 9
    assert reserve_grams(Decimal(20)) == 25
    assert reserve_grams(Decimal(10), ReservePolicy(Decimal("1.2"), Decimal(0))) == 12
    assert reserve_grams(None) is None
    assert to_grams(1_500) == Decimal("1.5")


# --- Time ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("problem", "finish"),
    [
        (enclosure(), "Fri 16 Jan 20:49:10"),
        (enclosure(rules=Rules(prefer_daytime_finish=True)), "Sat 17 Jan 13:51:46"),
        (
            enclosure(
                ALL_PLATES, spools=(*enclosure_spools()[:4], spool("White", "White", "5000"))
            ),
            "Fri 16 Jan 23:38:20",
        ),
        (enclosure(as_of=local("2026-03-27 18:00")), "Tue 31 Mar 11:50:42"),
        (enclosure(as_of=local("2026-10-23 18:00")), "Tue 27 Oct 09:50:42"),
    ],
    ids=["hours", "no-night-finish", "twelve", "clock-forward", "clock-back"],
)
def test_the_fastest_finish(problem: PlanningProblem, finish: str) -> None:
    result = plan(problem)

    assert result.status is PlanStatus.OPTIMAL
    assert finish_text(result) == finish
    assert local_text(result.fastest_finish_at) == finish


def test_no_overnight_running_is_impossible_because_of_plate_04() -> None:
    result = plan(enclosure(rules=Rules(no_overnight_running=True)))
    [blocker] = result.blockers

    assert result.status is PlanStatus.INFEASIBLE
    assert (blocker.kind, blocker.run_ids) == (BlockerKind.NO_OVERNIGHT_RUNNING, ("04",))
    assert (blocker.needed_s, blocker.available_s) == (74_409, 16 * 3600)
    assert finish_text(result) == "Sat 17 Jan 18:56:34"

    [overnight] = [p for p in result.proposals if p.kind is ProposalKind.ALLOW_OVERNIGHT]
    assert overnight.run_ids == ("04",)
    assert local_text(outcome_of(overnight).last_print_finish_at) == "Sun 18 Jan 14:23:20"


def test_plate_04_can_have_its_own_exception() -> None:
    problem = enclosure(rules=Rules(no_overnight_running=True))
    runs = tuple(
        replace(run, no_overnight_running=False) if run.id == "04" else run for run in problem.runs
    )
    result = plan(replace(problem, runs=runs))

    assert result.status is PlanStatus.OPTIMAL
    assert finish_text(result) == "Sun 18 Jan 14:23:20"


def test_the_last_finish_is_not_the_end_of_the_project() -> None:
    result = plan(enclosure())

    assert local_text(result.totals.project_complete_at) == "Fri 16 Jan 21:04:10"
    assert result.totals.print_s == 275_877
    assert result.totals.handling_s == 11 * 900

    as_of = enclosure().as_of
    assert result.totals.project_complete_at is not None
    elapsed = int((result.totals.project_complete_at - as_of).total_seconds())
    assert result.totals.waiting_s == elapsed - 275_877 - 11 * 900


# --- Finish tolerance ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("minutes", "tolerance", "finish", "visits"),
    [
        (750, 1800, "Tue 13 Jan 20:15:00", 2),
        (750, 0, "Tue 13 Jan 19:45:00", 3),
        (749, 1800, "Tue 13 Jan 19:44:00", 3),
        (749, 0, "Tue 13 Jan 19:44:00", 3),
    ],
)
def test_a_visit_can_be_saved_within_the_tolerance(
    minutes: int, tolerance: int, finish: str, visits: int
) -> None:
    result = plan(
        small(
            simple_run("2h", 7200),
            simple_run("3h", 10800),
            simple_run("long", minutes * 60),
            rules=Rules(finish_tolerance_s=tolerance),
        )
    )

    assert result.status is PlanStatus.OPTIMAL
    assert (finish_text(result), result.totals.visits) == (finish, visits)
    assert len(result.visits) == visits
    assert result.fastest_visits == 3


def test_the_reasons_say_what_waiting_bought() -> None:
    runs = (simple_run("2h", 7200), simple_run("3h", 10800), simple_run("long", 750 * 60))
    reasons = {reason.kind: reason for reason in plan(small(*runs)).reasons}

    assert reasons[WinReasonKind.SAVES_VISITS].later_s == 1800
    assert reasons[WinReasonKind.SAVES_VISITS].visits_saved == 1


@pytest.mark.parametrize("tolerance", [1800, 0])
def test_the_enclosure_needs_seven_visits_either_way(tolerance: int) -> None:
    result = plan(enclosure(rules=Rules(finish_tolerance_s=tolerance)))

    assert finish_text(result) == "Fri 16 Jan 20:49:10"
    assert (result.totals.visits, result.fastest_visits) == (7, 7)


# --- Loads, gates and second chances -------------------------------------------------------------


def test_five_spools_on_four_slots_need_a_changeover() -> None:
    result = plan(enclosure())
    loads = [load for visit in result.visits for load in visit.loads]

    assert result.totals.spool_loads == len(loads) == 5
    assert sum(1 for load in loads if load.replaces is not None) == 1
    assert {load.slot for load in loads} == {1, 2, 3, 4}


def test_plates_beyond_a_pending_gate_are_tentative() -> None:
    result = plan(enclosure())

    assert run_of(result, "01").tentative_gate_ids == ()
    assert run_of(result, "04").tentative_gate_ids == ("tests",)
    assert run_of(result, "07").tentative_gate_ids == ("rails", "tests")

    approved = tuple(replace(gate, state=GateState.PASSED) for gate in enclosure().gates)
    assert run_of(plan(enclosure(gates=approved)), "04").tentative_gate_ids == ()


def test_plate_06_has_no_second_try() -> None:
    risks = {risk.run_id: risk for risk in plan(enclosure()).retry_risks}

    assert "06" in risks
    assert risks["06"].shortfalls
    assert "01" not in risks


# --- Budget --------------------------------------------------------------------------------------


def test_running_out_of_time_is_not_impossible() -> None:
    result = plan(enclosure(budget=Budget(max_steps=1)))

    assert result.status in {PlanStatus.TIMED_OUT, PlanStatus.FEASIBLE}
    assert result.blockers == ()

    clock = iter(range(1_000_000))
    late = plan(enclosure(budget=Budget(time_limit_s=0.0)), clock=lambda: float(next(clock)))

    assert late.status is PlanStatus.TIMED_OUT
    assert late.planned == ()
    assert late.budget_exhausted


def test_33_runs_get_a_valid_plan_with_an_honest_status() -> None:
    runs = tuple(
        replace(run, id=f"{run.id}-{copy}", copy=copy)
        for run in enclosure().runs
        for copy in (1, 2, 3)
    )
    spools = tuple(
        replace(item, id=f"{item.id}-{copy}") for item in enclosure_spools() for copy in (1, 2, 3)
    )
    problem = enclosure(runs=runs, spools=spools, gates=())
    result = plan(problem)
    proven = {level.level for level in result.levels if level.proven}

    assert result.status is PlanStatus.FEASIBLE
    assert len(result.planned) == 33
    assert Level.FASTEST_FINISH not in proven
    assert check_plan(problem, result) == ()


def test_every_instant_is_utc() -> None:
    first = plan(enclosure()).planned[0]

    assert first.start_at == datetime.fromisoformat("2026-01-12T17:00:00+00:00")
    assert first.start_at is not None
    assert first.start_at.utcoffset() is not None
    assert first.start_at.tzname() == "UTC"
