"""One rule at a time: hours, clock changes, pins, gates, unknown facts, running prints."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from filamentry.planner.engine.reserve import channel_need
from filamentry.planner.engine.solver import plan
from filamentry.planner.engine.types import (
    ActiveRun,
    Allowances,
    BlockerKind,
    CompletedRun,
    DayException,
    DayKind,
    Deadline,
    Dependency,
    FilamentMatch,
    FitGate,
    GateState,
    InvalidProblemError,
    OperatorHours,
    OrderPin,
    PlanStatus,
    Printer,
    ProposalKind,
    Rules,
    Run,
    SpoolPin,
    StartPin,
    UnplacedReason,
    WeeklyWindow,
    WinReasonKind,
)

from .test_planner_engine_support import (
    CC2,
    DEMO_HOURS,
    MONDAY_EVENING,
    finish_text,
    local,
    local_text,
    outcome_of,
    planned_ids,
    run_of,
    simple_run,
    small,
    span,
    spool,
    spool_of,
)

HOUR = 3600
FRAME_S = 74_409

# --- Hours and clock changes ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("day", "finish", "offset_hours"),
    [
        ("2026-01-13", "Wed 14 Jan 03:00:09", 1),
        ("2026-03-28", "Sun 29 Mar 04:00:09", 2),
        ("2026-10-24", "Sun 25 Oct 02:00:09", 1),  # the second 02:00 of that night
    ],
)
def test_a_print_takes_real_seconds_across_a_clock_change(
    day: str, finish: str, offset_hours: int
) -> None:
    all_day = OperatorHours(
        "Europe/Brussels",
        tuple(WeeklyWindow(number, span("06:00", "23:00")) for number in range(7)),
    )
    result = plan(small(simple_run("04", FRAME_S), as_of=local(f"{day} 06:20"), hours=all_day))

    assert finish_text(result) == finish
    ended = result.totals.last_print_finish_at
    assert ended is not None
    offset = ended.astimezone(MONDAY_EVENING.tzinfo).utcoffset()
    assert offset is not None
    assert offset.total_seconds() == offset_hours * HOUR


def test_a_day_away_moves_the_work_and_only_that_day() -> None:
    away = DayException(date(2026, 1, 13), DayKind.AWAY)
    hours = replace(DEMO_HOURS, exceptions=(away,))
    runs = (simple_run("a", 12 * HOUR), simple_run("b", HOUR))

    normal = plan(small(*runs, order_pins=(OrderPin(("a", "b")),)))
    absent = plan(small(*runs, order_pins=(OrderPin(("a", "b")),), hours=hours))

    assert local_text(run_of(normal, "b").start_at) == "Tue 13 Jan 07:15:00"
    assert local_text(run_of(absent, "b").start_at) == "Wed 14 Jan 07:15:00"


def test_a_day_at_home_is_attended_while_awake() -> None:
    home = DayException(date(2026, 1, 13), DayKind.HOME)
    hours = replace(DEMO_HOURS, exceptions=(home,))
    runs = (simple_run("a", 15 * HOUR), simple_run("b", HOUR))
    result = plan(small(*runs, order_pins=(OrderPin(("a", "b")),), hours=hours))

    assert local_text(run_of(result, "b").start_at) == "Tue 13 Jan 09:15:00"


def test_the_three_night_rules_differ() -> None:
    """14 h from 18:00 runs through the night; 6 h ends in it; both may be removed later."""
    long_run = simple_run("a", 14 * HOUR)
    evening = simple_run("a", 6 * HOUR)

    no_running = Rules(no_overnight_running=True)
    daytime = Rules(prefer_daytime_finish=True)
    no_swaps = Rules(no_overnight_swaps=True)

    assert local_text(plan(small(long_run)).planned[0].start_at) == "Mon 12 Jan 18:00:00"
    assert local_text(plan(small(long_run, rules=no_running)).planned[0].start_at) == (
        "Tue 13 Jan 07:00:00"
    )
    assert local_text(plan(small(long_run, rules=daytime)).planned[0].start_at) == (
        "Mon 12 Jan 18:00:00"
    )
    assert local_text(plan(small(evening, rules=daytime)).planned[0].start_at) == (
        "Tue 13 Jan 07:00:00"
    )
    assert local_text(plan(small(evening, rules=no_swaps)).planned[0].start_at) == (
        "Mon 12 Jan 18:00:00"
    )


def test_no_swaps_at_night_also_holds_when_the_owner_is_there() -> None:
    late = OperatorHours(
        "Europe/Brussels",
        tuple(WeeklyWindow(day, span("18:00", "02:00")) for day in range(7)),
        sleep=DEMO_HOURS.sleep,
    )
    runs = (simple_run("a", 6 * HOUR), simple_run("b", HOUR))
    pins = (OrderPin(("a", "b")),)

    free = plan(small(*runs, hours=late, order_pins=pins))
    quiet = plan(small(*runs, hours=late, order_pins=pins, rules=Rules(no_overnight_swaps=True)))

    assert local_text(run_of(free, "b").start_at) == "Tue 13 Jan 00:15:00"
    assert local_text(run_of(quiet, "b").start_at) == "Tue 13 Jan 18:15:00"


def test_loading_handling_and_cooling_are_separate() -> None:
    allowances = Allowances(handling_s=600, cooling_s=1200, loading_s=300)
    result = plan(small(simple_run("a", HOUR), allowances=allowances))
    [run] = result.planned

    assert local_text(run.loading_start_at) == "Mon 12 Jan 18:00:00"
    assert local_text(run.start_at) == "Mon 12 Jan 18:05:00"
    assert local_text(run.finish_at) == "Mon 12 Jan 19:05:00"
    assert local_text(run.removal_start_at) == "Mon 12 Jan 19:25:00"
    assert local_text(result.totals.project_complete_at) == "Mon 12 Jan 19:35:00"
    assert result.totals.handling_s == 900
    assert result.totals.waiting_s == 1200


def test_a_print_waits_on_the_bed_when_that_saves_a_visit() -> None:
    """Both only fit by day. The first one can stay until the second one starts."""
    runs = (simple_run("a", 9 * HOUR), simple_run("b", 9 * HOUR))
    allowances = Allowances(handling_s=0, cooling_s=1200)
    rules = Rules(no_overnight_running=True, finish_tolerance_s=0)
    result = plan(small(*runs, allowances=allowances, rules=rules))

    assert result.totals.visits == 3
    assert local_text(result.planned[0].removal_start_at) == "Wed 14 Jan 07:00:00"


def test_without_any_free_moment_the_hours_are_the_blocker() -> None:
    result = plan(small(simple_run("a", HOUR), hours=OperatorHours("Europe/Brussels", ())))

    assert result.status is PlanStatus.INFEASIBLE
    assert result.blockers[0].kind is BlockerKind.OPERATOR_WINDOWS


# --- Pins and deadlines --------------------------------------------------------------------------


def test_three_kinds_of_pins_hold() -> None:
    runs = (simple_run("a", HOUR), simple_run("b", 2 * HOUR), simple_run("c", HOUR))
    spools = (spool("one", "Black", "500"), spool("two", "Black", "500"))
    result = plan(
        small(
            *runs,
            spools=spools,
            spool_pins=(SpoolPin("a", 1, "two"),),
            order_pins=(OrderPin(("c", "a")),),
            start_pins=(StartPin("b", local("2026-01-13 19:30")),),
        )
    )

    assert result.status is PlanStatus.OPTIMAL
    assert spool_of(result, "a") == "two"
    assert run_of(result, "c").position < run_of(result, "a").position
    assert local_text(run_of(result, "b").start_at) == "Tue 13 Jan 19:30:00"


def test_a_start_outside_the_hours_blocks_and_can_be_released() -> None:
    pin = StartPin("a", local("2026-01-13 12:00"))
    result = plan(small(simple_run("a", HOUR), start_pins=(pin,)))

    assert [blocker.kind for blocker in result.blockers] == [BlockerKind.START_PIN]
    assert [p.kind for p in result.proposals] == [ProposalKind.RELEASE_PIN]
    assert result.planned == ()


def test_a_hard_deadline_names_the_earliest_possible_moment() -> None:
    due = Deadline("party", "Party", ("a", "b"), local("2026-01-13 07:00"), hard=True)
    runs = (simple_run("a", 6 * HOUR), simple_run("b", 6 * HOUR), simple_run("c", HOUR))
    locked = Rules(locked=frozenset({BlockerKind.HARD_DEADLINE}))
    result = plan(small(*runs, deadlines=(due,), rules=locked))
    [blocker] = result.blockers

    assert result.status is PlanStatus.INFEASIBLE
    assert (blocker.kind, blocker.deadline_id) == (BlockerKind.HARD_DEADLINE, "party")
    assert local_text(blocker.earliest_at) == "Tue 13 Jan 18:15:00"
    assert planned_ids(result) == {"c"}

    [move] = [item for item in result.proposals if item.kind is ProposalKind.MOVE_DEADLINE]
    assert move.move_deadline_to == blocker.earliest_at
    assert move.relaxes_locked
    assert outcome_of(move).unplaced_run_ids == ()


def test_a_soft_deadline_ranks_above_the_finish() -> None:
    runs = (simple_run("a", 12 * HOUR), simple_run("b", 4 * HOUR))
    due = Deadline("due", "Due", ("a",), local("2026-01-13 08:00"), hard=False)
    result = plan(small(*runs, deadlines=(due,)))

    assert run_of(result, "a").position == 1
    assert result.reasons[0].kind is WinReasonKind.SOFT_DEADLINES_MET

    too_soon = replace(due, at=local("2026-01-12 20:00"))
    late = plan(small(*runs, deadlines=(too_soon,)))

    assert late.status is PlanStatus.OPTIMAL
    assert late.reasons[0].kind is WinReasonKind.SOFT_DEADLINES_LATE
    assert late.reasons[0].late_s == 11 * HOUR + 900


# --- Gates and dependencies ----------------------------------------------------------------------


def test_the_review_takes_attended_time() -> None:
    gate = FitGate("fit", "Fit", ("a",), ("b",), review_s=1800)
    result = plan(small(simple_run("a", HOUR), simple_run("b", HOUR), gates=(gate,)))

    assert local_text(run_of(result, "a").removal_end_at) == "Mon 12 Jan 19:15:00"
    assert local_text(run_of(result, "b").start_at) == "Mon 12 Jan 19:45:00"


def test_a_failed_test_keeps_its_dependents_out() -> None:
    gate = FitGate("fit", "Fit", ("a",), ("b",), state=GateState.FAILED)
    result = plan(
        small(
            simple_run("b", HOUR),
            simple_run("c", HOUR),
            simple_run("d", HOUR),
            completed=(CompletedRun("a"),),
            gates=(gate,),
            dependencies=(Dependency("b", "c"),),
        )
    )
    reasons = {item.run_id: (item.reason, item.waits_for) for item in result.unplaced}

    assert result.status is PlanStatus.FEASIBLE
    assert reasons == {
        "b": (UnplacedReason.GATE_FAILED, ("fit",)),
        "c": (UnplacedReason.WAITS_FOR_UNPLACED, ("b",)),
    }
    assert planned_ids(result) == {"d"}


# --- What nobody knows ---------------------------------------------------------------------------


def test_unknown_facts_keep_a_run_out_and_are_named() -> None:
    no_colour = Run("e", "e", "e", (channel_need(1, "PETG", None, Decimal(5)),), HOUR)
    result = plan(
        small(
            simple_run("a", None),
            simple_run("b", HOUR, grams=None),
            simple_run("c", HOUR),
            Run("d", "d", "d", (), HOUR),
            no_colour,
        )
    )
    missing = {item.run_id: item.missing for item in result.unplaced}

    assert result.status is PlanStatus.FEASIBLE
    assert missing == {
        "a": ("duration",),
        "b": ("grams:1",),
        "d": ("grams",),
        "e": ("colour:1",),
    }
    assert planned_ids(result) == {"c"}


def test_a_spool_nobody_weighed_is_not_empty_and_not_full() -> None:
    result = plan(small(simple_run("a", HOUR), spools=(spool("one", "Black", None),)))
    [left_out] = result.unplaced

    assert result.status is PlanStatus.FEASIBLE
    assert result.blockers == ()
    assert left_out.reason is UnplacedReason.UNKNOWN_SPOOL_AMOUNT
    assert left_out.missing == ("spool:one",)
    assert result.unknown_spool_ids == ("one",)


def test_a_plate_with_an_older_version_waits_for_permission() -> None:
    old = replace(simple_run("a", HOUR), holds_older_version=True)

    refused = plan(small(old))
    allowed = plan(small(replace(old, older_version_allowed=True)))

    assert [item.reason for item in refused.unplaced] == [UnplacedReason.OLDER_VERSION]
    assert allowed.status is PlanStatus.OPTIMAL


# --- Filament choice -----------------------------------------------------------------------------


def test_similar_filament_is_only_used_when_accepted() -> None:
    red = spool("red", "Red", "500")
    result = plan(small(simple_run("a", HOUR), spools=(red,)))
    assert result.blockers[0].kind is BlockerKind.NO_MATCHING_SPOOL

    accepted = (FilamentMatch(material="PETG", colour="red"),)
    need = channel_need(1, "PETG", "Black", Decimal(10), alternatives=accepted)
    run = replace(simple_run("a", HOUR), channels=(need,))
    assert spool_of(plan(small(run, spools=(red,))), "a") == "red"

    exact = replace(need, alternatives=(FilamentMatch(spool_id="other"),))
    blocked = plan(small(replace(run, channels=(exact,)), spools=(red,)))
    assert blocked.status is PlanStatus.INFEASIBLE


def test_a_print_only_moves_to_a_next_spool_when_allowed() -> None:
    spools = (spool("one", "Black", "60"), spool("two", "Black", "70"))
    run = simple_run("a", HOUR, grams="100")  # reserves 111 g

    whole = plan(small(run, spools=spools))
    split = plan(small(replace(run, allow_spool_switch=True), spools=spools))
    uses = split.planned[0].channels[0].uses

    assert whole.status is PlanStatus.INFEASIBLE
    assert len(uses) == 2
    assert sum(use.reserved_g for use in uses) == 111
    assert sum(use.estimate_g for use in uses) == 100
    assert len({use.slot for use in uses}) == 2


def test_two_channels_reserve_on_their_own_spools() -> None:
    channels = (
        channel_need(1, "PETG", "Black", Decimal(15)),
        channel_need(2, "PETG", "White", Decimal(5)),
    )
    run = replace(simple_run("a", HOUR), channels=channels)
    spools = (spool("black", "Black", "20"), spool("white", "White", "9"))

    result = plan(small(run, spools=spools))
    assert {item.spool_id: item.reserved_g for item in result.spools} == {"black": 20, "white": 9}

    one_slot = plan(small(run, spools=spools, printers=(Printer("one", "One", 1),)))
    [blocker] = one_slot.blockers
    assert blocker.kind is BlockerKind.CHANNEL_COUNT
    assert (blocker.needed_channels, blocker.available_channels) == (2, 1)


def test_a_printer_must_offer_what_the_slice_needs() -> None:
    run = replace(simple_run("a", HOUR), requires=frozenset({"nozzle:0.6"}))
    capable = Printer("big", "Big", 1, frozenset({"nozzle:0.6"}))

    assert plan(small(run)).blockers[0].kind is BlockerKind.PRINTER_CAPABILITY
    assert plan(small(run, printers=(CC2, capable))).planned[0].printer_id == "big"


# --- Work that already happened ------------------------------------------------------------------


def test_the_running_print_comes_off_first() -> None:
    active = ActiveRun("now", "cc2", local("2026-01-12 20:00"))
    result = plan(small(simple_run("a", HOUR), active=(active,)))

    assert [item.run_id for item in result.removals] == ["now"]
    assert local_text(run_of(result, "a").start_at) == "Mon 12 Jan 20:15:00"


def test_an_unknown_end_gives_an_order_without_clock_times() -> None:
    runs = (simple_run("a", HOUR), simple_run("b", HOUR))
    result = plan(
        small(*runs, active=(ActiveRun("now", "cc2", None),), order_pins=(OrderPin(("b", "a")),))
    )

    assert result.status is PlanStatus.FEASIBLE
    assert not result.has_clock_times
    assert [run.run_id for run in result.planned] == ["b", "a"]
    assert all(run.start_at is None and run.finish_at is None for run in result.planned)
    assert result.totals.last_print_finish_at is None
    assert result.totals.visits is None
    assert result.fastest_finish_at is None


# --- Several printers ----------------------------------------------------------------------------


def test_two_printers_share_the_work_but_not_a_spool() -> None:
    runs = (simple_run("a", 4 * HOUR), simple_run("b", 4 * HOUR))
    printers = (CC2, Printer("second", "Second", 1))

    together = plan(
        small(
            *runs,
            printers=printers,
            spools=(spool("one", "Black", "500"), spool("two", "Black", "14")),
            spool_pins=(SpoolPin("a", 1, "one"), SpoolPin("b", 1, "two")),
        )
    )
    in_turn = plan(small(*runs, printers=printers))

    assert finish_text(together) == "Mon 12 Jan 22:00:00"
    assert together.status is PlanStatus.FEASIBLE
    assert finish_text(in_turn) == "Tue 13 Jan 02:00:00"


# --- Input that contradicts itself ---------------------------------------------------------------


def test_contradicting_input_is_refused() -> None:
    a, b = simple_run("a", HOUR), simple_run("b", HOUR)
    circle = (Dependency("a", "b"), Dependency("b", "a"))

    with pytest.raises(InvalidProblemError):
        plan(small(a, b, dependencies=circle))

    with pytest.raises(InvalidProblemError):
        plan(small(a, a))

    with pytest.raises(InvalidProblemError):
        plan(small(a, completed=(CompletedRun("a"),)))

    with pytest.raises(InvalidProblemError):
        plan(small(a, spool_pins=(SpoolPin("a", 1, "nowhere"),)))


def test_nothing_to_plan_is_fine() -> None:
    result = plan(small())

    assert result.status is PlanStatus.OPTIMAL
    assert result.totals.last_print_finish_at is None
