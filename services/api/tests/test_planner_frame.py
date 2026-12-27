"""The tables, contracts and signals that every slice of the planner builds on."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core import plan_port
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Job, JobStatus, Lane, run_next_job
from filamentry.modules import build_job_registry
from filamentry.planner import listening, plan_store
from filamentry.planner import service as planner
from filamentry.planner.calculating.run import CALCULATE_JOB
from filamentry.planner.contracts import PlannerValues
from filamentry.planner.plan_contracts import (
    DraftKind,
    LeftOut,
    LeftOutBy,
    LeftOutReason,
    NightSwitches,
    PlanRun,
    PlanState,
)
from filamentry.planner.plan_models import (
    CalculationRow,
    PieceRow,
    PlanRow,
    PlanRunRow,
    ReminderRow,
)
from filamentry.planner.schemas_draft import DraftChange, field_of
from filamentry.planner.schemas_follow import NewReminder
from filamentry.spools.stock import mark_stock_changed
from tests.planner_scene import (
    PlannerScene,
    accepted_plan,
    label_prints,
    open_project,
    plate_06_failed,
    saturday_evening,
    times_of,
)

PLANNER = "/api/v1/planner"
ONE, TWO, THREE = (str(uuid4()) for _ in range(3))
MOMENT = "2026-01-15T17:15:00Z"
SOME_PLATE = {"project_id": ONE, "plate_id": TWO}


# --- The draft ------------------------------------------------------------------------------------

DRAFT_CHANGES: list[dict[str, Any]] = [
    {"kind": "copies", **SOME_PLATE, "copies": 2},
    {"kind": "needed", **SOME_PLATE, "is_optional": True},
    {"kind": "after", **SOME_PLATE, "after_plate_ids": [THREE]},
    {"kind": "fit_check", **SOME_PLATE, "waiting_plate_ids": [THREE]},
    {"kind": "overnight", **SOME_PLATE, "overnight": "never"},
    {"kind": "filament", **SOME_PLATE, "channel": 1, "always_spool_id": THREE},
    {"kind": "filament", **SOME_PLATE, "channel": 2, "always_spool_id": THREE},
    {"kind": "removed", **SOME_PLATE, "is_removed": True},
    {"kind": "print_again", **SOME_PLATE, "times": 1},
    {"kind": "pin", "run_id": ONE, "place": 3},
    {"kind": "spool", "run_id": ONE, "channel": 1, "spool_id": TWO},
    {"kind": "approval", "run_id": ONE, "channel": 1, "is_approved": True, "colour_name": "White"},
    {"kind": "left_out", "run_id": ONE, "is_left_out": True},
    {"kind": "deadline", "project_id": ONE, "deadline_at": MOMENT},
    {
        "kind": "parts",
        "project_id": ONE,
        "sets": 2,
        "parts": [{"part_id": TWO, "is_included": True}],
    },
    {"kind": "project_first", "project_id": ONE},
]


def test_every_value_in_the_draft_has_its_own_field() -> None:
    read = TypeAdapter(DraftChange)
    changes = [read.validate_python(one) for one in DRAFT_CHANGES]
    fields = [field_of(change) for change in changes]

    assert {change.kind for change in changes} == set(DraftKind)
    assert len(set(fields)) == len(changes)
    # What is stored comes back as it was.
    assert [read.validate_python(one.model_dump(mode="json")) for one in changes] == changes


def test_another_value_for_the_same_thing_has_the_same_field() -> None:
    read = TypeAdapter(DraftChange)
    third, last = (
        read.validate_python({"kind": "pin", "run_id": ONE, "place": place}) for place in (3, None)
    )

    assert field_of(third) == field_of(last)


# --- Without a plan -------------------------------------------------------------------------------


def test_without_a_plan_the_other_modules_hear_that_there_is_none() -> None:
    plan = plan_port.NoPlan()
    # Nothing is read from the database.
    session = Session()

    assert plan.next_planned(session) is None
    assert plan.planned_plates(session, [uuid4()]) == {}
    assert plan.effect_of_figures(session, uuid4()) is None


# --- Routes that aren't built yet -----------------------------------------------------------------

NOT_BUILT: list[tuple[str, str, dict[str, Any] | None]] = [
    ("POST", "/calculations", {}),
    ("GET", f"/calculations/{ONE}", None),
    ("POST", f"/calculations/{ONE}/cancel", None),
    ("POST", f"/calculations/{ONE}/longer", None),
    ("POST", "/nights", {}),
    ("GET", f"/proposals/{ONE}", None),
    ("POST", "/previews", {"change": {"kind": "draft", "changes": DRAFT_CHANGES}}),
    ("GET", "/start-now?back=22:00", None),
    ("GET", f"/plates/{ONE}/spools?also={TWO}&also={THREE}", None),
    ("POST", f"/proposals/{ONE}/accept", {"basis": "seen"}),
    ("POST", f"/proposals/{ONE}/turn-down", {"basis": "seen"}),
    ("POST", "/plan/accept-change", {"offer": "seen"}),
    ("GET", "/plan/remove", None),
    ("POST", "/plan/remove", {"plan_id": ONE}),
    ("GET", "/versions", None),
    ("GET", f"/versions/{ONE}", None),
    ("POST", f"/versions/{ONE}/propose", None),
    ("GET", "/draft", None),
    ("PATCH", "/draft", {"changes": DRAFT_CHANGES}),
    ("POST", "/draft/discard", None),
    ("GET", "/edit", None),
    ("GET", "/projects?show=needs_you&sort=deadline", None),
    ("POST", "/projects", {"models": [{"model_id": ONE}]}),
    ("GET", f"/projects/{ONE}/progress", None),
    ("POST", f"/projects/{ONE}/revisions/{TWO}", {"counts": True}),
    (
        "POST",
        "/pieces/move",
        {
            "attempt_id": ONE,
            "revision_id": TWO,
            "count": 1,
            "from_project_id": ONE,
            "to_project_id": TWO,
        },
    ),
    ("POST", "/pieces/failed", {"attempt_id": ONE, "revision_id": TWO, "count": 1}),
    ("GET", f"/fit?plate={ONE}", None),
    (
        "POST",
        "/fit",
        {"plates": [{"run_id": ONE, "parts": [{"part_id": TWO, "answer": "fits"}]}]},
    ),
    ("GET", "/add/models?filter=has_estimate", None),
    ("GET", "/page", None),
    ("GET", "/plates?filter=left_out&sort=number", None),
    ("GET", "/risk", None),
    ("GET", f"/runs/{ONE}/started", None),
    (
        "POST",
        f"/runs/{ONE}/started",
        {"started_at": MOMENT, "spools": [{"channel": 1, "spool_id": TWO}]},
    ),
    ("POST", f"/prints/{ONE}/link", {"run_id": TWO}),
    ("POST", f"/prints/{ONE}/outside", None),
    ("POST", f"/prints/{ONE}/ends", {"ends_at": MOMENT}),
    ("POST", f"/visits/{ONE}/missed", {"planned_at": MOMENT, "answer": "not_started"}),
    ("POST", "/reminders", {"attempt_id": ONE, "spool_id": TWO}),
    ("POST", "/reminders", {"run_id": ONE, "spool_id": TWO}),
    ("POST", f"/reminders/{ONE}/remove", None),
    ("POST", f"/runs/{ONE}/keep-out", None),
    ("POST", f"/runs/{ONE}/keep-risk", None),
    ("GET", "/calendar.ics", None),
]


@pytest.mark.postgres
def test_a_route_that_isnt_built_says_so_and_invents_nothing(client: TestClient) -> None:
    """A slice takes its routes off this list when it builds them."""
    answers = {}

    for method, path, body in NOT_BUILT:
        key = str(uuid4())
        response = client.request(
            method, f"{PLANNER}{path}", json=body, headers={"Idempotency-Key": key}
        )
        problem = response.json()
        answers[f"{method} {path}"] = (response.status_code, problem["code"], problem["about_key"])

    assert answers == dict.fromkeys(answers, (501, "not_built_yet", False))


@pytest.mark.parametrize("about", [{}, {"run_id": ONE, "attempt_id": THREE}])
def test_a_reminder_is_about_one_print(about: dict[str, str]) -> None:
    with pytest.raises(ValidationError, match="one print"):
        NewReminder.model_validate({**about, "spool_id": TWO})


# --- The scene ------------------------------------------------------------------------------------


def amounts(scene: PlannerScene) -> dict[str, tuple[float | None, float, float | None]]:
    """On the spool, reserved, and free for new plates."""
    found = {}

    for name in ("Black A", "Black B", "Black C", "Black D", "White"):
        net_g, reserved_g, new_g = scene.amounts(name)
        found[name] = (
            None if net_g is None else float(net_g),
            float(reserved_g),
            None if new_g is None else float(new_g),
        )

    return found


@pytest.mark.postgres
def test_the_accepted_plan_has_the_grams_and_times_of_the_design(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5, criteria 1 to 3."""
    scene = accepted_plan(session, monkeypatch)
    plan = plan_store.accepted_plan(session)

    assert amounts(scene) == {
        "Black A": (192, 174, 18),
        "Black B": (158, 150, 8),
        "Black C": (176, 162, 14),
        "Black D": (164, 158, 6),
        "White": (584, 565, 19),
    }
    assert plan is not None
    assert (plan.number, plan.totals.reserved_g, plan.totals.swap_s) == (1, Decimal(1209), 9900)
    assert [times_of(one.starts_at) for one in plan.runs[:3]] == [
        "Thu 18:15",
        "Thu 20:39",
        "Fri 07:15",
    ]
    assert times_of(plan.totals.last_print_ends_at) == "Mon 09:49"
    assert times_of(plan.totals.off_bed_at) == "Mon 18:00"


@pytest.mark.postgres
def test_a_print_outside_the_plan_leaves_nothing_for_new_plates_on_its_spools(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5: 28 g of black next to the plan on Thursday 18:16."""
    scene = label_prints(session, monkeypatch)

    assert {name: new_g for name, (_, _, new_g) in amounts(scene).items()} == {
        "Black A": 0,
        "Black B": 8,
        "Black C": 14,
        "Black D": 6,
        "White": 0,
    }


@pytest.mark.postgres
def test_on_saturday_evening_two_plates_hold_363_g(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5, criteria 25 and 27."""
    scene = saturday_evening(session, monkeypatch)
    reserved = {name: reserved_g for name, (_, reserved_g, _) in amounts(scene).items()}

    assert reserved["White"] == 510
    # 602 g for what hasn't started, and Frame and First rail pair.
    assert sum(reserved.values()) == 602 + 314 + 49


@pytest.mark.postgres
def test_after_plate_06_failed_its_spool_is_36_g_short_for_a_second_try(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5, criterion 12."""
    scene = plate_06_failed(session, monkeypatch)

    assert amounts(scene)["Black B"] == (114, 0, 114)


@pytest.mark.postgres
def test_a_spool_of_the_scene_can_be_replaced_by_two(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D5, criterion 5."""
    scene = open_project(session, monkeypatch, net_g={"White": ("292", "292")})

    assert [scene.amounts(name)[2] for name in ("White 1", "White 2")] == [292, 292]


# --- Storing plans --------------------------------------------------------------------------------


@pytest.fixture
def scene(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> Iterator[PlannerScene]:
    yield open_project(session, monkeypatch)


@pytest.mark.postgres
def test_a_plan_is_read_back_as_it_was_stored(scene: PlannerScene) -> None:
    left_out = PlanRun(
        run_id=uuid4(),
        plate_id=scene.plates["12"],
        project_id=scene.project_id,
        copy_number=1,
        try_number=1,
        is_demo=True,
        place=None,
        # Nobody knows its figures: that stays unknown.
        left_out=LeftOut(
            LeftOutBy.PLANNER,
            LeftOutReason.TOO_LITTLE_FILAMENT,
            channel=1,
            spool_id=scene.spools["White"],
            needed_g=Decimal(35),
            short_g=Decimal(16),
            at_least=True,
        ),
    )
    plan = scene.new_plan()
    plan = replace(
        plan,
        runs=(*plan.runs, left_out),
        night_switches=NightSwitches(True, False, (scene.plates["04"],)),
        draft={"pin": {"place": 3}},
    )
    moment = planner_now(scene)

    plan_id = plan_store.store_proposal(scene.session, plan, moment)
    stored = plan_store.read_plan(scene.session, plan_id)

    assert stored is not None
    assert (stored.state, stored.number, stored.made_at) == (PlanState.PROPOSAL, None, moment)
    assert stored.runs == plan.runs
    assert stored.totals == plan.totals
    assert (stored.night_switches, stored.draft) == (plan.night_switches, plan.draft)
    assert stored.made_with.settings == PlannerValues(
        **{name: getattr(plan.made_with.settings, name) for name in PlannerValues.__annotations__}
    )


def planner_now(scene: PlannerScene) -> datetime:
    assert scene.printer.clock_at is not None

    return scene.printer.clock_at


@pytest.mark.postgres
def test_there_is_one_open_proposal_and_one_accepted_plan(scene: PlannerScene) -> None:
    session = scene.session
    moment = planner_now(scene)
    first = plan_store.store_proposal(session, scene.new_plan(), moment)
    second = plan_store.store_proposal(session, scene.new_plan(), moment)

    replaced = plan_store.read_plan(session, first)
    assert replaced is not None
    assert (replaced.state, replaced.number, replaced.runs) == (PlanState.REPLACED, None, ())

    assert plan_store.mark_accepted(session, second, moment) == 1
    third = plan_store.store_proposal(session, scene.new_plan(), moment)
    assert plan_store.mark_accepted(session, third, moment + timedelta(hours=1)) == 2

    accepted = plan_store.accepted_plan(session)
    before = plan_store.read_plan(session, second)
    assert accepted is not None
    assert before is not None
    assert (accepted.plan_id, accepted.previous_plan_id) == (third, second)
    # An earlier version keeps what it planned.
    assert (before.state, before.number, len(before.runs)) == (PlanState.REPLACED, 1, 11)


@pytest.mark.postgres
def test_the_database_refuses_a_second_accepted_plan(scene: PlannerScene) -> None:
    session = scene.session
    plan_id = plan_store.store_proposal(session, scene.new_plan(), planner_now(scene))
    plan_store.mark_accepted(session, plan_id, planner_now(scene))
    other = plan_store.store_proposal(session, scene.new_plan(), planner_now(scene))
    row = session.get_one(PlanRow, other)
    row.state, row.number, row.accepted_at = PlanState.ACCEPTED, 2, planner_now(scene)

    with pytest.raises(IntegrityError, match="uq_planner_plans_accepted"):
        session.flush()


@pytest.mark.postgres
def test_accepting_a_plan_made_since_ends_the_exception_for_small_leftovers(
    scene: PlannerScene,
) -> None:
    """D5, "Order of what counts": the wish goes first only until such a plan is accepted."""
    session = scene.session
    old = plan_store.store_proposal(session, scene.new_plan(), planner_now(scene))
    plan_store.mark_accepted(session, old, planner_now(scene))

    for is_on in (False, True):
        settings = planner.get_preferences(session)
        planner.save_preferences(
            session, OWNER, replace(settings, avoid_leftovers=is_on), version=settings.version
        )

    assert goes_first(session)
    new = plan_store.store_proposal(session, scene.new_plan(), planner_now(scene))
    # A proposal alone doesn't end it.
    assert goes_first(session)
    plan_store.mark_accepted(session, new, planner_now(scene))
    assert not goes_first(session)


def goes_first(session: Session) -> bool:
    plan = plan_store.accepted_plan(session)
    assert plan is not None

    return planner.leftovers_go_first(session, plan.made_with.settings_version)


@pytest.mark.postgres
def test_a_piece_counts_for_one_project_also_a_stopped_one(scene: PlannerScene) -> None:
    piece = {"attempt_id": uuid4(), "revision_id": uuid4(), "piece_number": 1}
    scene.session.add(PieceRow(**piece, project_id=scene.project_id, reason="printed_before"))
    scene.session.flush()
    scene.session.add(PieceRow(**piece, project_id=scene.project_id, reason="moved"))

    with pytest.raises(IntegrityError, match="uq_planner_pieces"):
        scene.session.flush()


@pytest.mark.postgres
def test_a_reminder_can_wait_for_a_print_that_has_not_started(scene: PlannerScene) -> None:
    """ "Remind me after Frame", while Frame is still to print."""
    white = scene.spools["White"]
    after_frame = {"run_id": scene.runs["04"], "spool_id": white}
    scene.session.add(ReminderRow(**after_frame))
    scene.session.add(ReminderRow(attempt_id=uuid4(), spool_id=white))
    scene.session.flush()
    scene.session.add(ReminderRow(**after_frame))

    with pytest.raises(IntegrityError, match="uq_planner_reminders_run_id_spool_id"):
        scene.session.flush()


@pytest.mark.postgres
@pytest.mark.parametrize("names_both", [True, False])
def test_a_stored_reminder_names_one_print(scene: PlannerScene, names_both: bool) -> None:
    about = {"run_id": scene.runs["04"], "attempt_id": uuid4()} if names_both else {}
    scene.session.add(ReminderRow(**about, spool_id=scene.spools["White"]))

    with pytest.raises(IntegrityError, match="ck_planner_reminders_about_one_print"):
        scene.session.flush()


@pytest.mark.postgres
def test_only_one_proposal_is_calculated_at_a_time(session: Session) -> None:
    session.add(CalculationRow(kind="proposal", request={}, limit_s=60))
    # The nights run beside it.
    session.add(CalculationRow(kind="nights", request={}, limit_s=60))
    session.flush()
    session.add(CalculationRow(kind="proposal", request={}, limit_s=60))

    with pytest.raises(IntegrityError, match="uq_planner_calculations_busy"):
        session.flush()


@pytest.mark.postgres
def test_a_print_that_leaves_the_planning_list_stays_in_the_versions(scene: PlannerScene) -> None:
    """Versions are kept forever, so nothing of them hangs on a planned print."""
    session = scene.session
    plan_id = plan_store.store_proposal(session, scene.new_plan(), planner_now(scene))

    assert PlanRunRow.__table__.c.run_id.foreign_keys == set()
    assert plan_store.read_plan(session, plan_id) is not None


# --- Hearing about changes ------------------------------------------------------------------------


def waiting_jobs(factory: sessionmaker[Session]) -> int:
    with factory() as session:
        waiting = select(func.count()).where(
            Job.kind == listening.FOLLOW_JOB, Job.status == JobStatus.QUEUED
        )

        return session.scalar(waiting) or 0


def change_stock(factory: sessionmaker[Session], *spool_ids: UUID) -> None:
    """Each in a savepoint of its own, as the modules do it."""
    with unit_of_work(factory) as session:
        for spool_id in spool_ids:
            with session.begin_nested():
                mark_stock_changed(session, [spool_id])


@pytest.mark.postgres
def test_changes_put_one_job_in_the_queue_once_there_is_a_plan(
    scene: PlannerScene, session_factory: sessionmaker[Session]
) -> None:
    session = scene.session
    session.commit()
    change_stock(session_factory, *scene.spools.values())
    assert waiting_jobs(session_factory) == 0

    scene.accept()
    session.commit()
    assert waiting_jobs(session_factory) == 1

    # What waits already is enough for later changes.
    change_stock(session_factory, *scene.spools.values())
    assert waiting_jobs(session_factory) == 1


@pytest.mark.postgres
def test_a_change_that_isnt_saved_is_not_followed(
    scene: PlannerScene, session_factory: sessionmaker[Session]
) -> None:
    scene.session.commit()
    plan_store.store_proposal(scene.session, scene.new_plan(), planner_now(scene))
    scene.session.commit()

    with session_factory() as session:
        mark_stock_changed(session, [scene.spools["White"]])
        session.rollback()

    assert waiting_jobs(session_factory) == 0


@pytest.mark.postgres
def test_the_job_never_waits_for_a_calculation(
    scene: PlannerScene, session_factory: sessionmaker[Session]
) -> None:
    registry = build_job_registry()
    assert registry.kinds(Lane.PLANNING) == [CALCULATE_JOB]

    scene.accept()
    scene.session.commit()
    assert run_next_job(session_factory, registry, Lane.DEFAULT)
    assert waiting_jobs(session_factory) == 0
