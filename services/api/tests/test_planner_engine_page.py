"""The numbers in the acceptance criteria of the planner's page (D5), for one enclosure."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from filamentry.planner.engine.solver import plan
from filamentry.planner.engine.types import (
    AcceptedPlace,
    BlockerKind,
    CompletedRun,
    DayException,
    DayKind,
    Deadline,
    FilamentMatch,
    Level,
    PlacePin,
    PlanningProblem,
    PlanStatus,
    ProposalKind,
    SpoolPin,
)

from .test_planner_engine_support import (
    CC2,
    DEMO_HOURS,
    LABEL_ENDS,
    MAIN_PLATES,
    changed_run,
    changed_spool,
    enclosure_spools,
    finish_text,
    local,
    local_text,
    outcome_of,
    planned_ids,
    run_of,
    simple_run,
    small,
    spool,
    spool_of,
    thursday,
    times_of,
)

MINUTE = 60


def with_rules(problem: PlanningProblem, **changes: object) -> PlanningProblem:
    return replace(problem, rules=replace(problem.rules, **changes))  # type: ignore[arg-type]


def away(problem: PlanningProblem, *days: date) -> PlanningProblem:
    exceptions = tuple(DayException(day, DayKind.AWAY) for day in days)

    return replace(problem, hours=replace(DEMO_HOURS, exceptions=exceptions))


def only_frame_at_night(problem: PlanningProblem) -> PlanningProblem:
    problem = with_rules(problem, no_overnight_running=True)

    return changed_run(problem, "04", no_overnight_running=False)


def test_the_first_swap_on_an_idle_printer_is_a_whole_one() -> None:
    idle = replace(CC2, swap_before_first=True)
    result = plan(thursday(as_of=local("2026-01-15 17:40"), active=(), printers=(idle,)))

    assert result.status is PlanStatus.OPTIMAL
    assert local_text(run_of(result, "01").swap_start_at) == "Thu 15 Jan 18:00:00"
    assert times_of(result, "01") == ("Thu 15 Jan 18:15:00", "Thu 15 Jan 20:24:51")
    assert times_of(result, "02")[0] == "Thu 15 Jan 20:39:51"
    assert result.removals == ()
    assert (finish_text(result), result.totals.visits) == ("Mon 19 Jan 09:49:10", 7)
    assert result.totals.reserved_g == 1209


def test_the_plan_behind_the_label() -> None:
    result = plan(thursday())
    waits_on_the_bed = local("2026-01-19 18:00") - local("2026-01-19 09:49:10")

    assert result.status is PlanStatus.OPTIMAL
    assert times_of(result, "01")[0] == "Thu 15 Jan 19:16:00"
    assert (finish_text(result), result.totals.visits) == ("Mon 19 Jan 09:49:10", 7)
    assert local_text(result.totals.project_complete_at) == "Mon 19 Jan 18:15:00"

    # Swaps until the last print starts: the last removal comes after its end.
    assert result.totals.waiting_s is not None
    assert result.totals.handling_s == 12 * 15 * MINUTE
    waiting = timedelta(seconds=result.totals.waiting_s) - waits_on_the_bed
    from_now_to_the_label = LABEL_ENDS - local("2026-01-15 18:16")
    assert waiting - from_now_to_the_label == timedelta(hours=6, minutes=40, seconds=13)


@pytest.mark.parametrize(
    ("problem", "finish", "off_the_bed", "visits"),
    [
        (
            only_frame_at_night(thursday()),
            "Wed 21 Jan 09:49:10",
            "Wed 21 Jan 18:15:00",
            10,
        ),
        (
            with_rules(thursday(), prefer_daytime_finish=True),
            "Mon 19 Jan 20:49:10",
            "Mon 19 Jan 21:04:10",
            6,
        ),
        (
            thursday(place_pins=(PlacePin("06", 3),)),
            "Mon 19 Jan 12:28:18",
            "Mon 19 Jan 18:15:00",
            6,
        ),
        (
            away(thursday(), date(2026, 1, 17)),
            "Tue 20 Jan 00:02:36",
            "Tue 20 Jan 07:15:00",
            7,
        ),
        (
            thursday([plate for plate in MAIN_PLATES if plate not in {"10", "11"}]),
            "Sun 18 Jan 14:38:20",
            "Sun 18 Jan 14:53:20",
            4,
        ),
        (
            with_rules(
                thursday([plate for plate in MAIN_PLATES if plate not in {"10", "11"}]),
                finish_tolerance_s=0,
            ),
            "Sun 18 Jan 14:22:39",
            "Sun 18 Jan 14:37:39",
            5,
        ),
        (
            changed_run(thursday(), "11", no_overnight_running=True),
            "Mon 19 Jan 09:49:10",
            "Mon 19 Jan 18:15:00",
            7,
        ),
    ],
    ids=[
        "6-frame-at-night",
        "7-no-night-finish",
        "8-pinned",
        "9-away",
        "10-saves-a-visit",
        "10-no-tolerance",
        "30-never-overnight",
    ],
)
def test_the_end_and_the_visits(
    problem: PlanningProblem, finish: str, off_the_bed: str, visits: int
) -> None:
    result = plan(problem)

    assert result.status is PlanStatus.OPTIMAL
    assert (finish_text(result), result.totals.visits) == (finish, visits)
    assert local_text(result.totals.project_complete_at) == off_the_bed


def test_overnight_off_gives_no_plan_and_names_the_frame() -> None:
    result = plan(with_rules(thursday(), no_overnight_running=True))
    [blocker] = result.blockers

    assert (blocker.kind, blocker.run_ids) == (BlockerKind.NO_OVERNIGHT_RUNNING, ("04",))
    assert blocker.blocks_everything
    assert blocker.needed_s == 74_409
    # From the end of a swap that starts at 07:00 until 23:00.
    assert blocker.available_s == (15 * 60 + 45) * MINUTE

    kinds = [item.kind for item in result.proposals]
    assert ProposalKind.ALLOW_OVERNIGHT in kinds
    assert kinds[-1] is ProposalKind.PRINT_REST_FIRST


def test_no_print_ends_at_night_when_that_is_avoided() -> None:
    result = plan(with_rules(thursday(), prefer_daytime_finish=True))
    ends = [str(times_of(result, plate)[1])[-8:] for plate in MAIN_PLATES]

    assert all("07:00:00" <= end <= "23:00:00" for end in ends)


def test_a_pinned_plate_takes_exactly_its_place() -> None:
    result = plan(thursday(place_pins=(PlacePin("06", 3),)))
    order = [run.run_id for run in result.planned]

    assert set(order[:2]) == {"01", "02"}
    assert order[2] == "06"


def test_upper_panel_never_at_night_prints_on_friday() -> None:
    result = plan(changed_run(thursday(), "11", no_overnight_running=True))

    assert times_of(result, "11") == ("Fri 16 Jan 07:15:00", "Fri 16 Jan 19:31:05")


def test_two_smaller_white_spools_leave_out_the_frame() -> None:
    whites = (spool("White 1", "White", "292"), spool("White 2", "White", "292"))
    result = plan(thursday(spools=(*enclosure_spools()[:4], *whites)))
    [blocker] = result.blockers

    assert (blocker.run_ids, blocker.short_g) == (("04",), Decimal(22))
    assert not blocker.blocks_everything
    assert finish_text(result) == "Sun 18 Jan 15:03:20"
    assert result.totals.reserved_g == 895

    rest_first = result.proposals[-1]
    assert (rest_first.kind, rest_first.run_ids) == (ProposalKind.PRINT_REST_FIRST, ("04",))
    assert outcome_of(rest_first).reserved_g == 895


def test_a_deadline_counts_until_the_last_print_ends() -> None:
    due = Deadline("due", "Due", MAIN_PLATES, local("2026-01-18 23:00"), False, at_finish=True)
    result = plan(thursday(deadlines=(due,)))
    late = {level.level: level.value for level in result.levels}[Level.SOFT_DEADLINES]

    assert late == (10 * 60 + 49) * MINUTE + 10


def test_a_deadline_that_must_be_met_gives_no_plan() -> None:
    due = Deadline("due", "Due", MAIN_PLATES, local("2026-01-18 23:00"), True, at_finish=True)
    [blocker] = plan(thursday(deadlines=(due,)), with_proposals=False).blockers

    assert (blocker.kind, blocker.blocks_everything) == (BlockerKind.HARD_DEADLINE, True)
    assert local_text(blocker.earliest_at) == "Mon 19 Jan 09:49:10"


def test_the_plate_that_a_deadline_offers_to_leave_out_really_solves_it() -> None:
    due = Deadline("due", "Due", MAIN_PLATES, local("2026-01-18 23:00"), True, at_finish=True)
    [blocker] = plan(thursday(deadlines=(due,)), with_proposals=False).blockers
    left_out = blocker.leave_out_run_id
    assert left_out is not None

    kept = tuple(one for one in MAIN_PLATES if one != left_out)
    result = plan(thursday(kept, deadlines=(replace(due, run_ids=kept),)), with_proposals=False)

    assert result.blockers == ()
    assert result.status is PlanStatus.OPTIMAL


def test_a_deadline_that_no_single_plate_can_save_offers_none() -> None:
    due = Deadline("due", "Due", MAIN_PLATES, local("2026-01-16 08:00"), True, at_finish=True)
    [blocker] = plan(thursday(deadlines=(due,)), with_proposals=False).blockers

    assert blocker.kind is BlockerKind.HARD_DEADLINE
    assert blocker.leave_out_run_id is None


def test_a_lighter_spool_changes_the_spools_and_not_the_times() -> None:
    before = plan(thursday())
    after = plan(changed_spool(thursday(), "Black C", available_g=Decimal(160)))

    assert after.status is PlanStatus.OPTIMAL
    assert (spool_of(after, "10"), spool_of(after, "11")) == ("Black D", "Black C")
    assert [(r.run_id, r.start_at) for r in after.planned] == [
        (r.run_id, r.start_at) for r in before.planned
    ]


def test_the_plan_of_eight_days_and_how_late_tonight_can_get() -> None:
    sleeve = replace(simple_run("sleeve", 52 * MINUTE, grams="12.7"), rank=20)

    def problem(minutes_later: int, pins: tuple[PlacePin, ...]) -> PlanningProblem:
        base = thursday(place_pins=pins)
        base = replace(base, runs=(*base.runs, sleeve))
        base = away(only_frame_at_night(base), date(2026, 1, 17), date(2026, 1, 18))
        ends = LABEL_ENDS + timedelta(minutes=minutes_later)

        return replace(base, active=(replace(base.active[0], finish_at=ends),))

    # The sleeve is short enough to go before the first test print tonight.
    first = plan(problem(0, (PlacePin("sleeve", 1),)))
    kept = tuple(PlacePin(run.run_id, run.position) for run in first.planned)

    assert (finish_text(first), first.totals.visits) == ("Thu 22 Jan 20:49:10", 10)
    assert len(first.planned) == 12
    assert finish_text(plan(problem(25, kept))) == "Thu 22 Jan 20:49:10"
    assert finish_text(plan(problem(30, kept))) == "Sat 24 Jan 19:11:34"


def test_the_second_test_waits_for_its_slice_and_everything_follows() -> None:
    """Friday 07:01: the clip didn't fit, and the new version is ready at 18:00."""
    base = thursday()
    left = {"Black A": Decimal("170.46"), "White": Decimal("536.32")}
    repeat = replace(base.runs[0], id="01-again", waits_for_slice=True)
    repeat = replace(repeat, not_before=local("2026-01-16 18:00"))
    tests, rails = base.gates
    problem = replace(
        base,
        as_of=local("2026-01-16 07:01"),
        runs=(repeat, *(run for run in base.runs if run.id not in {"01", "02"})),
        completed=(CompletedRun("01"),),
        active=(replace(base.active[0], run_id="02", finish_at=local("2026-01-16 00:32")),),
        gates=(replace(tests, tests=("01-again", "02")), rails),
        spools=tuple(
            replace(item, available_g=left.get(item.id, item.available_g)) for item in base.spools
        ),
    )
    result = plan(problem)

    assert result.status is PlanStatus.OPTIMAL
    assert times_of(result, "01-again") == ("Fri 16 Jan 18:15:00", "Fri 16 Jan 20:24:51")
    assert str(finish_text(result)).startswith("Mon 19 Jan 22:15")
    assert {plate: spool_of(result, plate) for plate in ("01-again", "05", "06", "10", "11")} == {
        "01-again": "Black C",
        "05": "Black C",
        "06": "Black A",
        "10": "Black D",
        "11": "Black B",
    }


def test_a_new_black_spool_lets_the_failed_plate_print_again() -> None:
    """Plate 06 failed and was the last one. The spool arrives on Monday evening."""
    base = thursday(["06"], gates=())
    problem = replace(
        base, as_of=local("2026-01-19 18:00"), active=(), spools=(spool("New", "Black", "1000"),)
    )

    assert finish_text(plan(problem)) == "Tue 20 Jan 01:22:24"


def test_plates_with_unknown_figures_never_stop_the_others() -> None:
    """Two projects: one plate has no time, one no grams, and the enclosure is planned as ever."""
    without_time = replace(simple_run("hook", None), rank=30)
    without_grams = replace(simple_run("tray", 3600, grams=None), rank=31)
    alone = plan(thursday())
    problem = thursday()
    result = plan(replace(problem, runs=(*problem.runs, without_time, without_grams)))

    assert result.planned == alone.planned
    assert result.blockers == ()
    assert {item.run_id: item.missing for item in result.unplaced} == {
        "hook": ("duration",),
        "tray": ("grams:1",),
    }


def test_a_plate_held_to_a_finish_never_uses_a_spool_without_a_known_one() -> None:
    matte = FilamentMatch(finish="Matte")
    base = thursday(["01"], gates=())
    [run] = base.runs
    held = replace(run, channels=(replace(run.channels[0], only=matte),))
    spools = (
        spool("unknown", "Black", "500"),
        replace(spool("silk", "Black", "500"), finish="Silk"),
    )
    without = plan(replace(base, runs=(held,), spools=spools))

    assert planned_ids(without) == set()
    assert without.blockers[0].kind is BlockerKind.NO_MATCHING_SPOOL

    larger = [item for item in without.proposals if item.kind is ProposalKind.LARGER_SPOOL]
    assert outcome_of(larger[0]).added_run_ids == ("01",)

    with_matte = (*spools, replace(spool("matte", "Black", "50"), finish="matte"))
    assert spool_of(plan(replace(base, runs=(held,), spools=with_matte)), "01") == "matte"

    # Naming a spool doesn't make it matte.
    pinned = replace(base, runs=(held,), spools=with_matte, spool_pins=(SpoolPin("01", 1, "silk"),))
    assert planned_ids(plan(pinned)) == set()


def test_the_frame_across_the_night_the_clock_goes_forward() -> None:
    """The swap before it starts at 19:45, so that the print starts at 20:00."""
    problem = thursday(["04"], gates=(), active=(), as_of=local("2026-03-28 19:45"))

    assert times_of(plan(problem), "04") == ("Sat 28 Mar 20:00:00", "Sun 29 Mar 17:40:09")


def test_the_others_keep_their_order_when_a_plate_is_left_out() -> None:
    accepted = plan(thursday()).planned
    places = tuple(AcceptedPlace(run.run_id, run.position) for run in accepted)
    rest = [plate for plate in MAIN_PLATES if plate != "05"]
    result = plan(thursday(rest, accepted=places))
    levels = {level.level: level.value for level in result.levels}

    assert [run.run_id for run in result.planned] == [
        run.run_id for run in accepted if run.run_id != "05"
    ]
    assert levels[Level.MOVED_PLACES] == 0


def test_the_others_keep_their_order_when_the_engine_leaves_one_out() -> None:
    runs = [simple_run(name, 3600) for name in ("1", "2", "3", "4")]
    accepted = tuple(AcceptedPlace(run.id, place) for place, run in enumerate(runs, start=1))
    unknown = replace(runs[0], duration_s=None)
    result = plan(small(unknown, *runs[1:], accepted=accepted))

    assert [run.run_id for run in result.planned] == ["2", "3", "4"]
