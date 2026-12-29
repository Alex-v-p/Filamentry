"""Quick planning. The queue survives incomplete answers and never spends stock on read."""

from dataclasses import replace
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.errors import ConflictError
from filamentry.core.quick_contracts import QueueItem
from filamentry.planner import plan_store
from filamentry.planner.accepting import accept
from filamentry.planner.contracts import HourLine
from filamentry.planner.engine.types import (
    CompletedRun,
    Dependency,
    FitGate,
    GateState,
    PlanningProblem,
    Printer,
    SpoolPin,
)
from filamentry.planner.follow.row_status import FiguresOfRow, RowFacts, row_status
from filamentry.planner.plan_contracts import LeftOut, LeftOutBy, PlanLeftOutReason, RowStatus
from filamentry.planner.problem.eligible import eligible_problem, readiness
from filamentry.planner.routes_forecast import read_forecast
from filamentry.planner.setting_rules import merge_hours
from tests.test_planner_accept_support import NOTHING, new_desk
from tests.test_planner_engine_support import DEMO_HOURS, MONDAY_EVENING, simple_run, spool


def plates(count: int) -> PlanningProblem:
    return PlanningProblem(
        as_of=MONDAY_EVENING,
        runs=tuple(simple_run(str(i), 600, grams="24") for i in range(count)),
        spools=(spool("A", "Black", "232"),),
        printers=(Printer("one", "One", 4),),
        hours=DEMO_HOURS,
    )


def test_twelve_copies_eight_ready_two_missing_one_fit_one_short() -> None:
    problem = plates(12)
    problem = replace(
        problem,
        runs=(
            *problem.runs[:9],
            simple_run("9", None, grams="24"),
            simple_run("10", 600, grams=None),
            problem.runs[11],
        ),
        gates=(FitGate("test", "Fit", ("0",), ("11",)),),
    )
    waiting = readiness(problem)

    assert set(waiting) == {"8", "9", "10", "11"}
    assert "filament" in waiting["8"].lower()
    assert "time" in waiting["9"].lower()
    assert "grams" in waiting["10"].lower()
    assert "fit" in waiting["11"].lower()
    assert problem.spools[0].available_g == Decimal(232)


def test_no_hours_no_assumed_attendance_and_no_double_allocation() -> None:
    problem = plates(2)
    problem = replace(
        problem,
        hours=replace(problem.hours, weekly=()),
        spools=(spool("A", "Black", "29"),),
    )
    assert set(readiness(problem)) == {"1"}
    assert set(readiness(replace(problem, spools=()))) == {"0", "1"}


def test_missing_or_unresolved_dependency_never_disappears_or_blocks_other_work() -> None:
    problem = replace(
        plates(6),
        dependencies=(
            Dependency("0", "1"),
            Dependency("1", "0"),
            Dependency("1", "2"),
            Dependency("missing", "3"),
        ),
        gates=(FitGate("test", "Fit", ("4",), ("5",)),),
        spool_pins=(SpoolPin("2", 1, "A"),),
    )
    subset, waiting = eligible_problem(problem)
    assert [run.id for run in subset.runs] == ["4"]
    assert set(waiting) == {"0", "1", "2", "3", "5"}
    assert not subset.dependencies and not subset.spool_pins and not subset.gates


def test_finished_predecessor_unblocks_only_its_immediate_successor() -> None:
    problem = replace(
        plates(2),
        completed=(CompletedRun("done", MONDAY_EVENING),),
        dependencies=(Dependency("done", "0"), Dependency("0", "1")),
    )
    assert set(readiness(problem)) == {"1"}


def test_timetable_keeps_possible_fit_checks_but_the_queue_waits_for_the_answer() -> None:
    gate = FitGate("clip", "Clip", ("0",), ("1",))
    problem = replace(plates(3), gates=(gate,))
    scheduled, waiting = eligible_problem(problem, for_schedule=True)
    assert scheduled == problem
    assert waiting == {}
    assert set(readiness(problem)) == {"1"}

    for unavailable in (
        replace(gate, state=GateState.FAILED),
        replace(gate, tests=("missing",)),
    ):
        reduced, waiting = eligible_problem(
            replace(problem, gates=(unavailable,)), for_schedule=True
        )
        assert [run.id for run in reduced.runs] == ["0", "2"]
        assert set(waiting) == {"1"}
        assert not reduced.gates


def test_fit_cycle_and_missing_slice_do_not_release_their_dependents() -> None:
    problem = plates(4)
    problem = replace(
        problem,
        gates=(FitGate("clip", "Clip", ("0",), ("1",)),),
        dependencies=(Dependency("1", "0"), Dependency("1", "2")),
    )
    scheduled, waiting = eligible_problem(problem, for_schedule=True)
    assert set(waiting) == {"0", "1", "2"}
    assert [run.id for run in scheduled.runs] == ["3"]
    assert not scheduled.gates

    problem = replace(
        problem,
        runs=(replace(problem.runs[0], waits_for_slice=True), *problem.runs[1:]),
        dependencies=(Dependency("1", "2"),),
    )
    scheduled, waiting = eligible_problem(problem, for_schedule=True)
    assert set(waiting) == {"0", "1", "2"}
    assert [run.id for run in scheduled.runs] == ["3"]
    assert not scheduled.gates


def test_a_must_rule_refusal_stays_visible_unless_independent_work_can_go_ahead() -> None:
    from filamentry.planner.calculating.subset import has_independent_work

    problem = replace(
        plates(3),
        gates=(FitGate("clip", "Clip", ("0",), ("1",)),),
        dependencies=(Dependency("0", "2"),),
    )
    assert not has_independent_work(problem, {"1"})
    assert has_independent_work(replace(problem, dependencies=()), {"1"})


def test_revised_slice_can_rejoin_without_releasing_an_old_estimate() -> None:
    problem = plates(1)
    old = replace(problem.runs[0], waits_for_slice=True)
    assert not eligible_problem(replace(problem, runs=(old,)))[0].runs
    assert eligible_problem(problem)[0].runs == problem.runs


def test_unknown_material_is_never_an_automatic_match_even_with_a_pin() -> None:
    problem = replace(
        plates(1),
        spools=(replace(spool("A", "Black", "100"), material=None),),
        spool_pins=(SpoolPin("0", 1, "A"),),
    )
    assert "0" in readiness(problem)
    assert not eligible_problem(problem)[0].runs


def test_not_found_is_neither_scheduled_nor_a_shortage() -> None:
    from filamentry.imports.contracts import EstimateState

    facts = RowFacts(
        figures=FiguresOfRow(EstimateState.CURRENT),
        left_out=LeftOut(LeftOutBy.PLANNER, PlanLeftOutReason.NOT_FOUND),
    )
    assert row_status(facts) is RowStatus.NOT_FOUND


def test_hours_preserve_unspecified_and_empty_and_merge_only_equivalent_ranges() -> None:
    assert merge_hours(None) is None
    assert merge_hours(()) == ()
    assert merge_hours((HourLine("19:30", "21:00"), HourLine("19:00", "20:00"))) == (
        HourLine("19:00", "21:00"),
    )


@pytest.mark.postgres
@pytest.mark.usefixtures("client")
def test_wishes_without_runs_and_existing_copies_survive_reads(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = new_desk(session, monkeypatch)
    wish = QueueItem(
        item_id=uuid4(),
        project_id=None,
        run_ids=[],
        missing_part_ids=[uuid4()],
        state="waiting",
        reasons=["Add the file."],
        version=1,
    )
    first = read_forecast(session, [wish])
    assert first == read_forecast(session, [wish])
    assert len({row.run_id for row in first.rows}) == len(first.rows)
    assert any(row.run_id == desk.run("01") for row in first.rows)
    [missing] = [row for row in first.rows if row.item_id == wish.item_id]
    assert missing.run_id is None and missing.reasons == wish.reasons
    assert all(row.reserved_g is None for row in first.rows)
    assert desk.reserved() == NOTHING


@pytest.mark.postgres
@pytest.mark.usefixtures("client")
def test_skipped_wish_keeps_its_copy_without_taking_the_next_place(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = new_desk(session, monkeypatch)
    wish = QueueItem(
        item_id=uuid4(),
        project_id=None,
        run_ids=[desk.run("01")],
        missing_part_ids=[],
        state="skipped",
        reasons=[],
        version=2,
    )
    view = read_forecast(session, [wish])
    [copy] = [row for row in view.rows if row.item_id == wish.item_id]
    assert copy.state == "waiting" and copy.reasons == ["Skipped for now."]
    assert view.next_run_id != copy.run_id
    assert desk.reserved() == NOTHING


@pytest.mark.postgres
@pytest.mark.usefixtures("client")
def test_feasible_only_refuses_stale_or_empty_schedule_and_keeps_stock(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from filamentry.activity.contracts import OWNER

    desk = new_desk(session, monkeypatch)
    for stale in (False, True):
        proposal = (
            desk.propose()
            if stale
            else desk.propose(desk.changed(lambda run: replace(run, had_started=True)))
        )
        stored = plan_store.read_plan(session, proposal)
        assert stored is not None
        with pytest.raises(ConflictError) as refused:
            accept.accept(
                session,
                OWNER,
                proposal,
                seen_basis="old" if stale else stored.basis.fingerprint,
                feasible_only=True,
            )
        assert refused.value.code == ("plan_changed" if stale else "nothing_planned")
        assert desk.reserved() == NOTHING


def test_merge_changes_only_supplied_channel_fields_and_preserves_exact_values() -> None:
    from filamentry.imports.contracts import ChannelRequirement
    from filamentry.imports.manual import merge_channels

    lines = [
        ChannelRequirement(1, "PLA", "Red", None, Decimal("12.345")),
        ChannelRequirement(2, "PLA", "Blue", None, Decimal("6")),
    ]
    edited = replace(lines[1], grams=None, material=None)
    assert merge_channels(lines, [edited], {2: {"grams"}}) == [
        lines[0],
        replace(lines[1], grams=None),
    ]


def test_repeated_channels_refused_instead_of_overwriting_one() -> None:
    from filamentry.core.errors import InvalidInputError
    from filamentry.imports.contracts import ChannelRequirement
    from filamentry.imports.manual import merge_channels

    line = ChannelRequirement(1, None, None, None, Decimal("10"))
    with pytest.raises(InvalidInputError, match="once"):
        merge_channels([], [line, line], {})


@pytest.mark.postgres
@pytest.mark.usefixtures("client")
def test_failed_copy_has_one_durable_retry_even_before_a_schedule(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy import select

    from filamentry.planner.follow.round import keep_retries
    from filamentry.planner.models import RunRow
    from filamentry.planner.problem.build import ask, planner_now
    from filamentry.printer.contracts import AttemptState, OwnerResult
    from filamentry.printer.saved_form import Confirmation
    from tests.planner_scene import _used

    desk = new_desk(session, monkeypatch)
    scene = desk.scene
    scene.set_clock("2026-01-16 07:15")
    scene._log(
        "01",
        AttemptState.FAILED,
        form=Confirmation(result=OwnerResult.FAILED, lines=(_used(scene.spools["Black A"], None),)),
    )
    before = scene.amounts("Black A")
    pending = read_forecast(session, [])
    [retry_row] = [
        row for row in pending.rows if row.reasons == ["Waiting for this copy to be saved."]
    ]
    assert retry_row.state == "waiting" and retry_row.reserved_g is None
    assert retry_row.run_id not in ask(session, planner_now(session)).book.runs
    keep_retries(session)
    keep_retries(session)
    [retry] = session.scalars(select(RunRow).where(RunRow.retry_of_id == desk.run("01")))
    assert (retry.try_number, retry.copy_number) == (2, 1)
    assert retry.id == retry_row.run_id
    assert retry.id in ask(session, planner_now(session)).book.runs
    ids = [row.run_id for row in read_forecast(session, []).rows]
    assert ids.count(retry.id) == 1
    assert desk.run("01") not in ids
    assert scene.amounts("Black A") == before


@pytest.mark.postgres
@pytest.mark.usefixtures("client")
def test_partial_fit_does_not_clear_other_checks_and_failure_needs_no_reason(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Quick plan §2 makes the reason optional, while it must still match the verdict."""
    from filamentry.activity.contracts import OWNER
    from filamentry.core.errors import InvalidInputError
    from filamentry.planner import fit_checks
    from filamentry.planner.schemas_builds import FitAnswers
    from tests.test_planner_calculate_support import add_fit_checks

    scene = new_desk(session, monkeypatch).scene
    add_fit_checks(scene)
    scene.set_clock("2026-01-16 07:15")
    scene.finish("01")
    view = fit_checks.open_checks(session, scene.plates["01"])
    plate = next(one for one in view.plates if one.plate.run_id == scene.runs["01"])
    contradictory = FitAnswers.model_validate(
        {
            "plates": [
                {
                    "run_id": plate.plate.run_id,
                    "parts": [{"part_id": plate.parts[0].part_id, "answer": "fits"}],
                    "reason": "too_tight",
                }
            ]
        }
    )
    with pytest.raises(InvalidInputError, match="A reason only goes with a part"):
        fit_checks.save_answers(session, OWNER, contradictory)
    assert fit_checks.open_checks(session, scene.plates["01"]).plates == view.plates

    answer = FitAnswers.model_validate(
        {
            "plates": [
                {
                    "run_id": plate.plate.run_id,
                    "parts": [{"part_id": plate.parts[0].part_id, "answer": "does_not_fit"}],
                }
            ]
        }
    )
    saved = fit_checks.save_answers(session, OWNER, answer)
    assert not saved.all_fit and saved.is_open and saved.needs_new_plan
    after = fit_checks.open_checks(session, scene.plates["01"])
    checked = next(one for one in after.plates if one.plate.run_id == plate.plate.run_id)
    assert checked.reason is None
    assert {part.part_id: part.answer for part in checked.parts} == {
        part.part_id: "does_not_fit" if part.part_id == plate.parts[0].part_id else part.answer
        for part in plate.parts
    }


def test_only_the_held_copy_may_use_the_last_grams() -> None:
    problem = replace(plates(2), spools=(spool("A", "Black", "0"),))
    assert set(readiness(problem, held={("1", 1, "A"): Decimal(29)})) == {"0"}


@pytest.mark.postgres
@pytest.mark.usefixtures("client")
def test_schedule_removal_keeps_queue_and_running_hold(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from filamentry.activity.contracts import OWNER
    from filamentry.planner import removing

    desk = new_desk(session, monkeypatch)
    accepted = desk.accept()
    desk.scene.set_clock("2026-01-15 20:00")
    desk.scene.start("01")
    before = {row.run_id: row for row in read_forecast(session, []).rows}
    removed = removing.remove_plan(session, OWNER, accepted.plan_id)
    after = {row.run_id: row for row in read_forecast(session, []).rows}
    assert before.keys() == after.keys()
    assert removed.kept_g == before[desk.run("01")].reserved_g
    assert after[desk.run("01")].reserved_g == removed.kept_g > 0
    assert after[desk.run("02")].reserved_g is None
    assert removed.freed_g > 0


@pytest.mark.postgres
@pytest.mark.usefixtures("client")
def test_outside_print_without_an_end_does_not_get_a_copy_or_future_times(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = new_desk(session, monkeypatch)
    desk.accept()
    before = read_forecast(session, [])
    desk.scene.set_clock("2026-01-15 18:02")
    desk.scene.start_label()
    after = read_forecast(session, [])
    assert {row.run_id for row in before.rows} == {row.run_id for row in after.rows}
    assert all(row.starts_at is None for row in after.rows)
    assert after.basis != before.basis
    assert all(row.state != "running" for row in after.rows)


@pytest.mark.postgres
@pytest.mark.usefixtures("client")
@pytest.mark.parametrize("marked_outside", [False, True])
def test_logged_or_explicitly_outside_print_stays_independent_despite_a_matching_name(
    session: Session,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    marked_outside: bool,
) -> None:
    from filamentry.activity.contracts import OWNER
    from filamentry.planner import marks
    from filamentry.planner.follow.round import follow_plan
    from filamentry.printer.contracts import AttemptOrigin
    from tests.planner_scene import accepted_plan

    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-15 18:16")
    attempt = scene.start_label()
    attempt.label = "01_Clip and sleeve tests.gcode"
    if marked_outside:
        attempt.origin = AttemptOrigin.OBSERVED
        marks.leave_outside(session, OWNER, attempt.id)

    session.commit()
    [before] = [row for row in read_forecast(session, []).rows if row.run_id == scene.runs["01"]]
    follow_plan(session_factory)
    follow_plan(session_factory)
    session.refresh(attempt)
    assert attempt.planned_run_id is None and attempt.plate_id is None
    [after] = [row for row in read_forecast(session, []).rows if row.run_id == scene.runs["01"]]
    assert after.state == before.state
    assert after.state in ("ready", "waiting")
    assert after.reserved_g == before.reserved_g


@pytest.mark.postgres
@pytest.mark.usefixtures("client")
def test_new_stock_revision_refuses_even_a_feasible_subset(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from filamentry.activity.contracts import OWNER
    from filamentry.spools import service as spools
    from filamentry.spools.administration import NewReading

    desk = new_desk(session, monkeypatch)
    proposal = desk.propose(desk.without("06"))
    stored = plan_store.read_plan(session, proposal)
    assert stored is not None
    spools.record_reading(
        session, OWNER, desk.scene.spools["Black B"], NewReading(rough_net_g=Decimal(400))
    )
    with pytest.raises(ConflictError) as refused:
        accept.accept(
            session, OWNER, proposal, seen_basis=stored.basis.fingerprint, feasible_only=True
        )
    assert refused.value.context["changed"] == ["weight"]
    assert desk.reserved() == NOTHING


@pytest.mark.parametrize(("month", "day", "hours"), [(3, 29, 2), (10, 25, 4)])
def test_merged_swap_hours_use_elapsed_time_across_dst(month: int, day: int, hours: int) -> None:
    from datetime import date, time

    from filamentry.planner.engine.calendar import Calendar
    from filamentry.planner.engine.types import OperatorHours, TimeSpan, WeeklyWindow

    lines = merge_hours((HourLine("01:00", "03:30"), HourLine("03:00", "04:00")))
    assert lines is not None
    [line] = lines
    span = TimeSpan(time.fromisoformat(line.start), time.fromisoformat(line.end))
    windows = OperatorHours("Europe/Brussels", (WeeklyWindow(6, span),))
    attended = Calendar(windows, date(2026, month, day), 1).attended
    assert attended.longest == hours * 3600


@pytest.mark.postgres
@pytest.mark.usefixtures("client")
def test_copy_coverage_rejects_missing_repeated_or_foreign_answers(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from filamentry.planner.calculating.subset import check_coverage
    from tests.test_planner_calculate_support import solve_here

    new_desk(session, monkeypatch)
    question, answer = solve_here(session)
    check_coverage(question, answer)
    first, *rest = answer.planned
    for wrong in ((), (first, first), (replace(first, run_id=str(uuid4())),)):
        with pytest.raises(ValueError, match="exactly once"):
            check_coverage(question, replace(answer, planned=(*wrong, *rest)))


@pytest.mark.postgres
def test_one_stale_answer_is_recalculated_without_accepting(
    client: TestClient,
    session: Session,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from filamentry.core.database import unit_of_work
    from filamentry.planner.calculating import run, solver_process
    from filamentry.spools.stock import mark_stock_changed
    from tests.test_planner_calculate_support import calculate

    desk = new_desk(session, monkeypatch)
    session.commit()
    calls = 0

    def change_during_first_solve(*args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        result = solver_process.solve(*args, **kwargs)
        if calls == 1:
            with unit_of_work(session_factory) as other:
                mark_stock_changed(other, [desk.scene.spools["Orange 1"]])

        return result

    monkeypatch.setattr(run, "solve", change_during_first_solve)
    answer = calculate(client, session_factory)
    assert calls == 2
    assert answer["outcome"] == "new_plan"
    assert desk.reserved() == NOTHING
    assert plan_store.accepted_plan(session) is None


@pytest.mark.postgres
def test_equivalent_overlaps_save_as_one_range_without_assuming_weekday_availability(
    client: TestClient,
) -> None:
    """Quick plan §2 makes hours optional and merges equivalent overlaps."""
    from tests.test_planner_settings_support import line, read, saved, undo

    before = read(client)
    result = saved(client, weekend_hours=[line("09:00", "12:00"), line("11:00", "13:00")])
    assert result["weekend_hours"] == [line("09:00", "13:00")]
    assert result["weekday_hours"] is None
    assert result["hours_owner"] == "owner"
    undo(client, result["event_id"])
    restored = read(client)
    for field in ("weekday_hours", "weekend_hours", "hours_owner"):
        assert restored[field] == before[field]


@pytest.mark.postgres
def test_undo_of_a_separate_day_group_leaves_explicitly_empty_days_alone(
    client: TestClient,
) -> None:
    from tests.test_planner_settings_support import UNDO, line, read, saved, undo

    hours = [line("19:00", "21:00")]
    saved(client, weekday_hours=hours)
    second = saved(client, weekend_hours=hours)
    saved(client, weekday_hours=[])
    before = read(client)
    preview = client.get(f"{UNDO}/{second['event_id']}")
    assert preview.status_code == 200
    assert preview.json()["changes"] == {"weekend_hours": {"from": hours, "to": None}}
    assert read(client) == before
    undone = undo(client, second["event_id"])
    assert undone["changes"] == preview.json()["changes"]
    cleared = read(client)
    assert cleared["weekday_hours"] == []
    assert cleared["weekend_hours"] is None
    assert cleared["hours_owner"] == "owner"
    undo(client, undone["event_id"])
    restored = read(client)
    assert restored["weekday_hours"] == []
    assert restored["weekend_hours"] == hours


@pytest.mark.postgres
@pytest.mark.parametrize("weekend", [None, []])
def test_last_hours_can_be_cleared_and_undone(
    client: TestClient, weekend: list[dict[str, str]] | None
) -> None:
    """Quick plan §2 allows removing every range, including explicitly emptying both groups."""
    from tests.test_planner_settings_support import line, read, saved, undo

    hours = [line("19:00", "21:00")]
    saved(client, weekday_hours=hours, weekend_hours=None)
    cleared = saved(client, weekday_hours=[], weekend_hours=weekend)
    assert cleared["weekday_hours"] == []
    assert cleared["weekend_hours"] == weekend
    undone = undo(client, cleared["event_id"])
    restored = read(client)
    assert restored["weekday_hours"] == hours
    assert restored["weekend_hours"] is None
    undo(client, undone["event_id"])
    repeated = read(client)
    assert repeated["weekday_hours"] == []
    assert repeated["weekend_hours"] == weekend


@pytest.mark.postgres
def test_http_forecast_is_read_only_without_a_schedule(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = new_desk(session, monkeypatch)
    session.commit()
    url = "/api/v1/planner/queue/forecast"
    response = client.get(url)
    assert response.status_code == 200
    view = response.json()
    assert client.get(url).json() == view
    assert view["ready"] + view["waiting"] == len(view["rows"])
    assert view["next_run_id"] in {row["run_id"] for row in view["rows"]}
    assert all(row["reserved_g"] is None for row in view["rows"])
    assert desk.reserved() == NOTHING


@pytest.mark.postgres
@pytest.mark.usefixtures("client")
def test_partial_patch_updates_time_and_preserves_a_precise_colour(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from filamentry.activity.contracts import OWNER
    from filamentry.imports import manual
    from filamentry.imports.models import Estimate

    scene = new_desk(session, monkeypatch).scene
    scene.enter_figures("01", "12.345")
    estimate_id = manual.set_manual_estimate(
        session,
        OWNER,
        scene.plates["01"],
        channels=[],
        total_grams=None,
        duration_s=1234,
        patch=True,
        supplied={"duration_s"},
        channel_fields={},
    )
    estimate = session.get_one(Estimate, estimate_id)
    assert estimate.duration_s == 1234
    assert Decimal(estimate.channels[0]["grams"]) == Decimal("12.345")


@pytest.mark.postgres
@pytest.mark.usefixtures("client")
def test_time_only_replacement_is_distinct_from_a_partial_edit(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from filamentry.activity.contracts import OWNER
    from filamentry.imports import manual
    from filamentry.imports.models import Estimate

    scene = new_desk(session, monkeypatch).scene
    scene.enter_figures("01", "12.345")
    replacement = manual.set_manual_estimate(
        session,
        OWNER,
        scene.plates["01"],
        channels=[],
        total_grams=None,
        duration_s=1234,
        patch=False,
    )
    saved = session.get_one(Estimate, replacement)
    assert saved.duration_s == 1234
    assert saved.total_grams is None
    assert all(line.get("grams") is None for line in saved.channels)


@pytest.mark.postgres
def test_http_time_only_patch_preserves_the_saved_grams_on_replay(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = new_desk(session, monkeypatch).scene
    scene.enter_figures("01", "12.345")
    session.commit()
    url = f"/api/v1/imports/plates/{scene.plates['01']}/estimates"
    headers = {"Idempotency-Key": str(uuid4())}
    body = {"patch": True, "duration_s": 1234, "channels": []}
    response = client.post(url, json=body, headers=headers)
    assert response.status_code == 201
    saved = response.json()
    assert saved["duration_s"] == 1234
    assert saved["total_grams"] == "12.345"
    assert saved["channels"][0]["grams"] == "12.345"
    assert client.post(url, json=body, headers=headers).json() == saved
