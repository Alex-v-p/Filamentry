"""From the plan, the draft and the facts of now to a plan (docs/design/D5.md, "Calculating")."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from filamentry.core.quantities import ceil_grams
from filamentry.demo.data import at
from filamentry.planner.follow.spoken_ends import keep_end
from filamentry.planner.plan_contracts import (
    CalculationOutcome,
    LeftOutBy,
    LeftOutReason,
    NewPlan,
)
from filamentry.planner.problem.build import ask, planner_now
from filamentry.printer import service as printer
from tests.planner_scene import (
    PlannerScene,
    accepted_plan,
    label_prints,
    open_project,
    plate_06_failed,
    saturday_evening,
    times_of,
)
from tests.test_planner_calculate_support import (
    add_fit_checks,
    new_plan,
    run_in,
    runs_by_number,
    use_the_draft_table,
)

pytestmark = pytest.mark.postgres


@pytest.fixture(autouse=True)
def stored_draft(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    use_the_draft_table(monkeypatch)


def reserved_per_spool(scene: PlannerScene, plan: NewPlan) -> dict[str, Decimal]:
    names = {spool_id: name for name, spool_id in scene.spools.items()}
    found: defaultdict[str, Decimal] = defaultdict(Decimal)

    for run in plan.runs:
        for line in run.lines:
            if line.spool_id is not None and line.reserved_g is not None:
                found[names[line.spool_id]] += line.reserved_g

    return dict(found)


def the_label_ends(session: Session, moment: str = "2026-01-15 19:01") -> None:
    [label] = [one for one in printer.unsettled_prints(session) if one.planned_run_id is None]
    keep_end(session, label.attempt_id, at(moment))


# --- The first plan -------------------------------------------------------------------------------


def test_the_first_plan_on_an_idle_printer(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5, criteria 1 and 2."""
    scene = open_project(session, monkeypatch)
    add_fit_checks(scene)
    plan = new_plan(session)
    runs = runs_by_number(scene, plan)

    assert (times_of(runs["01"].starts_at), times_of(runs["01"].ends_at)) == (
        "Thu 18:15",
        "Thu 20:24",
    )
    assert (times_of(runs["02"].starts_at), times_of(runs["02"].ends_at)) == (
        "Thu 20:39",
        "Thu 23:32",
    )
    assert times_of(plan.totals.last_print_ends_at) == "Mon 09:49"
    assert times_of(plan.totals.off_bed_at) == "Mon 18:00"
    assert (plan.totals.plates_planned, plan.totals.plates_total) == (11, 11)
    assert (plan.totals.reserved_g, plan.totals.visits) == (Decimal(1209), 7)
    assert plan.is_proven

    minutes = [
        round(seconds / 60)
        for seconds in (plan.totals.print_s, plan.totals.swap_s, plan.totals.waiting_s)
        if seconds is not None
    ]
    assert minutes == [76 * 60 + 38, 2 * 60 + 45, 8 * 60 + 46]


def test_a_first_plan_while_a_print_uses_two_spools(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5, criterion 41: 01 fits next to nothing else, and White is in use."""
    scene = open_project(session, monkeypatch)
    scene.set_clock("2026-01-15 18:16")
    scene.start_label()
    the_label_ends(session)
    plan = new_plan(session)
    planned = [run for run in plan.runs if run.place is not None]
    left_out = [run for run in plan.runs if run.left_out is not None]
    in_use = {scene.spools["Black A"], scene.spools["White"]}

    assert times_of(planned[0].starts_at) == "Thu 19:16"
    assert not in_use & {line.spool_id for run in planned for line in run.lines}
    assert len(planned) + len(left_out) == 11
    assert all(run.left_out is not None and run.left_out.reason is not None for run in left_out)
    frame = run_in(plan, scene.runs["04"]).left_out
    assert frame is not None
    assert (frame.reason, frame.spool_id) == (LeftOutReason.SPOOL_IN_USE, scene.spools["White"])


# --- Next to an accepted plan ---------------------------------------------------------------------


def test_plates_that_had_a_spool_in_use_keep_it(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5, criterion 72, second part: nothing changes on Thursday 18:16."""
    scene = label_prints(session, monkeypatch)
    the_label_ends(session)
    add_fit_checks(scene)
    plan = new_plan(session)

    assert reserved_per_spool(scene, plan) == {
        "Black A": 174,
        "Black B": 150,
        "Black C": 162,
        "Black D": 158,
        "White": 565,
    }
    assert times_of(runs_by_number(scene, plan)["01"].starts_at) == "Thu 19:16"
    assert times_of(plan.totals.last_print_ends_at) == "Mon 09:49"
    assert plan.totals.waiting_s is not None
    assert round(plan.totals.waiting_s / 60) == 7 * 60 + 25


def test_the_nut_holder_is_at_least_16_g_short(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5, criterion 4."""
    scene = label_prints(session, monkeypatch)
    the_label_ends(session)
    scene.add_plates("12")
    left_out = run_in(new_plan(session), scene.runs["12"]).left_out

    assert left_out is not None
    assert (left_out.by, left_out.reason) == (
        LeftOutBy.PLANNER,
        LeftOutReason.TOO_LITTLE_FILAMENT,
    )
    assert left_out.spool_id == scene.spools["White"]
    assert (left_out.needed_g, left_out.short_g, left_out.at_least) == (
        Decimal(35),
        Decimal(16),
        True,
    )


def test_printed_plates_stay_and_the_shortage_is_that_of_now(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5, criterion 25: 9 g short on Saturday evening."""
    scene = saturday_evening(session, monkeypatch)
    scene.add_plates("12")
    plan = new_plan(session)
    runs = runs_by_number(scene, plan)
    started = [number for number, run in runs.items() if run.had_started]
    left_out = runs["12"].left_out

    assert sorted(started) == ["01", "02", "03", "04", "10"]
    assert [runs[number].place for number in ("01", "02", "10", "04", "03")] == [1, 2, 3, 4, 5]
    assert left_out is not None
    assert left_out.short_g is not None
    # Pages round what is short up. The scene doesn't say which spool 04 printed from, so White
    # counts as in use here, and "at least" isn't looked at.
    assert ceil_grams(left_out.short_g) == 9
    assert times_of(plan.totals.last_print_ends_at) == "Mon 09:49"

    minutes = [
        round(seconds / 60)
        for seconds in (plan.totals.print_s, plan.totals.swap_s, plan.totals.waiting_s)
        if seconds is not None
    ]
    assert minutes == [36 * 60 + 20, 90, 59]


def test_a_failed_plate_gets_a_second_try_that_is_36_g_short(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5, criterion 12."""
    scene = plate_06_failed(session, monkeypatch)
    plan = new_plan(session)
    [retry] = [run for run in plan.runs if run.try_number == 2]

    assert retry.plate_id == scene.plates["06"]
    assert retry.left_out is not None
    assert (retry.left_out.reason, retry.left_out.short_g) == (
        LeftOutReason.TOO_LITTLE_FILAMENT,
        Decimal(36),
    )
    assert retry.left_out.spool_id == scene.spools["Black B"]
    # The same question names the same print, though nothing is stored for it.
    assert [run.run_id for run in new_plan(session).runs if run.try_number == 2] == [retry.run_id]
    assert (plan.totals.plates_planned, plan.totals.plates_total) == (10, 11)


# --- Nothing to calculate -------------------------------------------------------------------------


def test_without_the_end_of_the_running_print_nothing_is_calculated(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    label_prints(session, monkeypatch)
    question = ask(session, planner_now(session))

    assert question.why_not is CalculationOutcome.END_UNKNOWN


def test_nothing_starts_on_the_seconds_before_now(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-15 19:30")
    [first, *_] = [run for run in new_plan(session).runs if run.place == 1]

    assert first.starts_at is not None
    assert first.starts_at >= planner_now(session) + timedelta(minutes=15)
