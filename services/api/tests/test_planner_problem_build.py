"""From the plan, the draft and the facts of now to a plan (docs/design/D5.md, "Calculating")."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.quantities import ceil_grams
from filamentry.core.signals import Provenance
from filamentry.demo.data import at
from filamentry.imports import service as imports
from filamentry.imports.contracts import NotPlannable
from filamentry.planner import plan_store
from filamentry.planner import service as planner
from filamentry.planner.calculating.new_plan import About, is_same_plan, make_plan
from filamentry.planner.contracts import NewPlanItem
from filamentry.planner.engine.solver import plan as solve
from filamentry.planner.models import ProjectRow, RunRow
from filamentry.planner.plan_contracts import (
    CalculationOutcome,
    DraftKind,
    LeftOut,
    LeftOutBy,
    LeftOutReason,
    NewPlan,
)
from filamentry.planner.plan_models import DraftChangeRow
from filamentry.planner.problem.book import run_id_of
from filamentry.planner.problem.build import ask, planner_now
from filamentry.planner.schemas_draft import CopiesChange, LeftOutChange, PinChange
from filamentry.printer import attempts, completion
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState, OwnerResult
from filamentry.printer.saved_form import Confirmation
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading
from filamentry.spools.contracts import UsageLine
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
    add_model,
    change_draft,
    new_plan,
    run_in,
    runs_by_number,
    solve_here,
    spool_names,
    the_label_ends,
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


def test_a_colour_whose_grams_are_unknown_keeps_only_its_own_spool(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5, criterion 42: 9 g of Black A, and "Don't know yet" for White."""
    scene = open_project(session, monkeypatch)
    scene.set_clock("2026-01-15 19:05")
    label = scene.start_label()
    lines = (
        UsageLine(scene.spools["Black A"], 1, Decimal(9), Provenance.MANUAL),
        UsageLine(scene.spools["White"], 2, None, Provenance.MANUAL),
    )
    completion.confirm(
        session, OWNER, label, Confirmation(result=OwnerResult.GOOD, lines=lines), "confirm"
    )
    plan = new_plan(session)
    used = {line.spool_id for run in plan.runs for line in run.lines if line.spool_id}
    whites = [run_in(plan, scene.runs[number]).left_out for number in ("02", "04", "09")]

    assert scene.spools["Black A"] in used
    assert scene.spools["White"] not in used
    assert [None if one is None else one.reason for one in whites] == [
        LeftOutReason.SPOOL_IN_USE
    ] * 3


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


# --- The owner's wishes ---------------------------------------------------------------------------


def test_left_out_by_the_owner_stays_out_with_what_waits_for_it(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5, criterion 34, and "02 isn't planned" for a plate that waits for a fit check."""
    scene = open_project(session, monkeypatch)
    add_fit_checks(scene)
    left_out = LeftOutChange(kind=DraftKind.LEFT_OUT, run_id=scene.runs["03"], is_left_out=True)
    change_draft(session, left_out)
    runs = runs_by_number(scene, new_plan(session))

    assert runs["03"].left_out == LeftOut(LeftOutBy.OWNER)
    assert {number for number, run in runs.items() if run.left_out} == {"03", "07", "08", "09"}
    assert runs["07"].left_out == LeftOut(
        LeftOutBy.PLANNER,
        LeftOutReason.WAITS_FOR_PLATE,
        waits_for_run_id=scene.runs["03"],
    )


def accept_with_the_draft(scene: PlannerScene) -> None:
    """Only the record of the plan, and then the draft is empty, as accepting leaves them."""
    session = scene.session
    now = planner_now(session)
    plan_store.lock_planner(session)
    plan_id = plan_store.store_proposal(session, new_plan(session), now)
    plan_store.mark_accepted(session, plan_id, now)
    session.execute(delete(DraftChangeRow))
    session.flush()


def test_a_pin_goes_on_in_every_next_plan_until_it_is_taken_away(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pin stands only in the draft of a plan, so each new plan has to take it over."""
    scene = open_project(session, monkeypatch)
    add_fit_checks(scene)
    hood = scene.runs["06"]
    name = f"pin:{hood}"
    change_draft(session, PinChange(kind=DraftKind.PIN, run_id=hood, place=3))
    accept_with_the_draft(scene)
    following = new_plan(session)

    assert run_in(following, hood).place == 3
    assert following.draft[name]["place"] == 3

    # Twice in a row: the second plan got it from the first one, not from the draft of now.
    accept_with_the_draft(scene)
    assert new_plan(session).draft[name]["place"] == 3

    change_draft(session, PinChange(kind=DraftKind.PIN, run_id=hood, place=None))
    accept_with_the_draft(scene)
    assert name not in new_plan(session).draft


def test_a_pin_ends_when_its_print_has_started(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = open_project(session, monkeypatch)
    change_draft(session, PinChange(kind=DraftKind.PIN, run_id=scene.runs["01"], place=1))
    accept_with_the_draft(scene)
    scene.set_clock("2026-01-15 22:00")
    scene.finish("01")

    assert new_plan(session).draft == {}


def with_a_fan_guard(session: Session, scene: PlannerScene) -> tuple[UUID, UUID, UUID]:
    """Another project with one plate, planned first. Returns the project, its plate and print."""
    model_id, plate_id = add_model(scene, "Fan guard", "10", 60)
    added = planner.add_item(session, OWNER, NewPlanItem(model_id, (plate_id,)))
    [run_id] = added.run_ids
    change_draft(session, PinChange(kind=DraftKind.PIN, run_id=run_id, place=1))

    return added.project_id, plate_id, run_id


def finish_the_fan_guard(
    session: Session, scene: PlannerScene, guard: tuple[UUID, UUID, UUID]
) -> None:
    """Printed and confirmed, and with that its project is finished."""
    project_id, plate_id, run_id = guard
    scene.set_clock("2026-01-15 19:05")
    lines = (UsageLine(scene.spools["Black A"], 1, Decimal(10), Provenance.MANUAL),)
    attempts.log(
        session,
        OWNER,
        NewAttempt(
            AttemptState.SUCCEEDED,
            plate_id=plate_id,
            planned_run_id=run_id,
            started_at=at("2026-01-15 17:55"),
            ended_at=at("2026-01-15 18:55"),
            form=Confirmation(result=OwnerResult.GOOD, lines=lines),
        ),
        "the fan guard",
    )
    session.get_one(ProjectRow, project_id).state = "finished"
    session.flush()


def test_the_plan_is_still_the_same_when_one_project_is_finished(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5, K24.5: nothing has to change, so there is no proposal."""
    scene = open_project(session, monkeypatch)
    add_fit_checks(scene)
    guard = with_a_fan_guard(session, scene)
    accept_with_the_draft(scene)
    finish_the_fan_guard(session, scene, guard)
    question, result = solve_here(session)
    plan = make_plan(session, question, result, About(()))

    assert guard[2] not in {run.run_id for run in plan.runs}
    assert is_same_plan(question, plan)

    # Something that does change is still seen.
    hood = PinChange(kind=DraftKind.PIN, run_id=scene.runs["06"], place=4)
    question, result = solve_here(session, changes=[hood])
    assert not is_same_plan(question, make_plan(session, question, result, About(())))


def test_a_pin_keeps_its_place_across_the_end_of_another_project(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fourth, after the guard and the two tests, is third of what is left without the guard."""
    scene = open_project(session, monkeypatch)
    add_fit_checks(scene)
    guard = with_a_fan_guard(session, scene)
    hood = scene.runs["06"]
    change_draft(session, PinChange(kind=DraftKind.PIN, run_id=hood, place=4))
    accept_with_the_draft(scene)
    assert run_in(new_plan(session), hood).place == 4

    finish_the_fan_guard(session, scene, guard)
    assert run_in(new_plan(session), hood).place == 3

    # A place that is chosen now counts the guard, like the page of the accepted plan.
    later = PinChange(kind=DraftKind.PIN, run_id=hood, place=5)
    assert run_in(new_plan(session, changes=[later]), hood).place == 4

    # And in the plans after it, that never knew the guard.
    accept_with_the_draft(scene)
    assert run_in(new_plan(session), hood).place == 3


def test_a_spool_chosen_earlier_counts_only_while_the_filament_is_there(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5, criterion 16, for a plate whose spool was chosen with "Add to plan"."""
    scene = label_prints(session, monkeypatch)
    add_fit_checks(scene)
    the_label_ends(session)
    black_c = scene.spools["Black C"]
    session.get_one(RunRow, scene.runs["10"]).chosen_spools = [
        {"channel": 1, "spool_id": str(black_c), "approved": None}
    ]
    session.flush()
    assert spool_names(scene, new_plan(session))["10"] == "Black C"

    spools.record_reading(
        session,
        OWNER,
        black_c,
        NewReading(rough_net_g=Decimal(160), place_at=at("2026-01-15 18:16")),
    )
    session.flush()

    assert spool_names(scene, new_plan(session))["10"] == "Black D"


def test_another_copy_is_a_new_print_with_the_same_name_every_time(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5, criterion 45: a copy gets nothing on a spool in use, though its plate is on it."""
    scene = label_prints(session, monkeypatch)
    the_label_ends(session)
    assert scene.project_id is not None
    change_draft(
        session,
        CopiesChange(
            kind=DraftKind.COPIES,
            project_id=scene.project_id,
            plate_id=scene.plates["01"],
            copies=2,
        ),
    )
    plan = new_plan(session)
    copies = [run for run in plan.runs if run.plate_id == scene.plates["01"]]
    [first, second] = sorted(copies, key=lambda run: run.copy_number)

    assert first.lines[0].spool_id == scene.spools["Black A"]
    assert second.run_id == run_id_of(scene.project_id, scene.plates["01"], 2, 1)
    assert second.left_out is not None or second.lines[0].spool_id != scene.spools["Black A"]


def test_the_order_of_the_input_changes_nothing(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = open_project(session, monkeypatch)
    add_fit_checks(scene)
    problem = ask(session, planner_now(session)).problem
    turned = replace(
        problem,
        runs=problem.runs[::-1],
        spools=problem.spools[::-1],
        gates=problem.gates[::-1],
        dependencies=problem.dependencies[::-1],
    )

    assert solve(turned).planned == solve(problem).planned


# --- What counts as printed -----------------------------------------------------------------------


def test_a_failed_print_without_its_grams_isnt_planned_again_yet(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5, "After a failure": not until the grams are known. What waits for its fit isn't planned
    either: no print is coming that can be checked."""
    scene = accepted_plan(session, monkeypatch)
    add_fit_checks(scene)
    scene.set_clock("2026-01-16 07:00")
    lines = (UsageLine(scene.spools["Black A"], 1, None, Provenance.MANUAL),)
    attempts.log(
        session,
        OWNER,
        NewAttempt(
            AttemptState.FAILED,
            plate_id=scene.plates["01"],
            planned_run_id=scene.runs["01"],
            started_at=at("2026-01-15 19:45"),
            ended_at=at("2026-01-15 20:30"),
            form=Confirmation(result=OwnerResult.FAILED, lines=lines),
        ),
        "a failed test",
    )

    plan = new_plan(session)
    runs = runs_by_number(scene, plan)

    assert all(run.try_number == 1 for run in plan.runs)
    assert {number for number, run in runs.items() if run.place is not None} == {"01", "02"}
    assert runs["04"].left_out == LeftOut(
        LeftOutBy.PLANNER,
        LeftOutReason.WAITS_FOR_PLATE,
        waits_for_run_id=scene.runs["01"],
    )


def test_colours_of_a_plain_gcode_are_reserved_apart(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5, criterion 46: 14 g and 6 g, never 17 g for both."""
    scene = open_project(session, monkeypatch)
    model_id, plate_id = add_model(scene, "Name plate", "9.80", 60, white_g="2.60")
    planner.add_item(session, OWNER, NewPlanItem(model_id, (plate_id,)))
    [run] = [one for one in new_plan(session).runs if one.plate_id == plate_id]

    assert [line.reserved_g for line in run.lines] == [14, 6]
    assert len({line.slot for line in run.lines}) == 2


def test_a_plate_without_figures_never_stops_the_others(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5, criterion 19. It was added while it had figures."""
    scene = open_project(session, monkeypatch)
    model_id, plate_id = add_model(scene, "Hook", "5", 30)
    planner.add_item(session, OWNER, NewPlanItem(model_id, (plate_id,)))
    known = imports.figures_for_new_plan

    def without(session: Session, plate_ids: Sequence[UUID], **options: Any) -> Any:
        found = known(session, plate_ids, **options)

        return found | {one: NotPlannable(one, None) for one in plate_ids if one == plate_id}

    monkeypatch.setattr(imports, "figures_for_new_plan", without)
    found = new_plan(session)
    [hook] = [run for run in found.runs if run.plate_id == plate_id]

    assert hook.left_out == LeftOut(LeftOutBy.PLANNER, LeftOutReason.NO_ESTIMATE)
    assert (hook.duration_s, hook.lines[0].estimate_g) == (None, None)
    assert (found.totals.plates_planned, found.totals.plates_total) == (11, 12)
    assert found.totals.reserved_g == 1209
