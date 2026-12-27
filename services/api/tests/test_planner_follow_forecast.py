"""The accepted plan on the clock as it is now (docs/design/D5.md, "While the plan runs")."""

from dataclasses import replace
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from filamentry.demo.data import at
from filamentry.planner import plan_store
from filamentry.planner.follow.forecast import forecast
from filamentry.planner.follow.spoken_ends import SaidMoment, keep_moment
from filamentry.planner.plan_contracts import EndKnownFrom, ExtraPrint, Forecast, ForecastRun
from filamentry.printer import service as printer
from filamentry.printer.contracts import AttemptState, OwnerResult
from filamentry.printer.models import Attempt
from tests.filament_scene import follow
from tests.planner_scene import (
    BY_NUMBER,
    MAIN_PLATES,
    PLANNED,
    STARTED,
    PlannerScene,
    accepted_plan,
    label_prints,
    saturday_evening,
    times_of,
)
from tests.test_planner_follow_page import accept_again

pytestmark = pytest.mark.postgres


def now_for(session: Session) -> Forecast:
    found = forecast(session)
    assert found is not None

    return found


def run_of(scene: PlannerScene, number: str) -> ForecastRun:
    return next(one for one in now_for(scene.session).runs if one.run_id == scene.runs[number])


def order_of(scene: PlannerScene, found: Forecast) -> list[str]:
    numbers = {run_id: number for number, run_id in scene.runs.items()}

    return [numbers[one.run_id] for one in found.runs]


@pytest.fixture
def scene(session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> PlannerScene:
    return accepted_plan(session, monkeypatch)


def test_without_an_accepted_plan_there_is_nothing_to_follow(
    session: Session, client: TestClient
) -> None:
    assert forecast(session) is None


def test_a_plan_that_runs_on_time_has_the_times_it_was_made_with(scene: PlannerScene) -> None:
    """Criterion 1."""
    found = now_for(scene.session)

    assert order_of(scene, found) == [number for number, *_ in PLANNED]
    assert times_of(found.runs[0].starts_at) == "Thu 18:15"
    assert times_of(found.last_print_ends_at) == "Mon 09:49"
    assert times_of(found.off_bed_at) == "Mon 18:00"
    assert len(found.visits) == 7


def test_the_end_that_the_owner_said_moves_the_plan(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 1: after the label, from 19:01. The latest start of 01 is 20:35."""
    scene = label_prints(session, monkeypatch)
    [label] = printer.unsettled_prints(session)

    unknown = now_for(session)
    keep_moment(session, SaidMoment.ENDS, label.attempt_id, at("2026-01-15 19:01"))
    found = now_for(session)

    assert not unknown.has_clock_times
    assert unknown.visits == ()
    assert unknown.last_print_ends_at is None
    assert all(one.starts_at is None for one in unknown.runs)
    assert found.end_known_from is EndKnownFrom.OWNER
    assert times_of(found.runs[0].starts_at) == "Thu 19:16"
    assert times_of(found.runs[1].starts_at) == "Thu 21:40"
    assert times_of(found.last_print_ends_at) == "Mon 09:49"
    assert times_of(found.latest_arrival_at) == "Thu 20:20"
    assert scene.plan_id == found.plan_id


def test_a_late_start_moves_only_the_times(scene: PlannerScene) -> None:
    """Criterion 14."""
    scene.set_clock("2026-01-15 19:30")
    found = now_for(scene.session)

    assert [times_of(one.starts_at) for one in found.runs[:3]] == [
        "Thu 19:45",
        "Thu 22:09",
        "Fri 07:15",
    ]
    assert times_of(found.runs[1].ends_at) == "Fri 01:02"
    assert times_of(found.last_print_ends_at) == "Mon 09:49"


def first_plate_starts(scene: PlannerScene, planned: str, *, hours: int) -> None:
    """The plan is made now, and its first plate waits, so that it doesn't end at night."""
    current = plan_store.accepted_plan(scene.session)
    assert current is not None
    starts_at = at(planned)
    accept_again(
        scene,
        replace(
            current.runs[0],
            starts_at=starts_at,
            ends_at=starts_at + timedelta(hours=hours),
            duration_s=hours * 3600,
        ),
        avoid_night_ends=True,
    )


def test_a_first_plate_that_the_plan_makes_wait_keeps_its_start(scene: PlannerScene) -> None:
    scene.set_clock("2026-01-15 20:00")
    first_plate_starts(scene, "2026-01-16 07:15", hours=8)
    accepted = now_for(scene.session)
    scene.set_clock("2026-01-15 21:30")
    later = now_for(scene.session)

    for found in (accepted, later):
        assert times_of(found.runs[0].starts_at) == "Fri 07:15"
        assert times_of(found.runs[0].ends_at) == "Fri 15:15"
        assert times_of(found.visits[0].first_action_at) == "Fri 07:00"


@pytest.mark.parametrize(
    ("planned", "hours", "starts"),
    [
        # The plan had the end of the label at 21:00.
        ("2026-01-15 21:15", 1, "Thu 19:00"),
        ("2026-01-16 07:15", 3, "Thu 19:00"),
        ("2026-01-16 07:15", 8, "Fri 07:15"),
    ],
)
def test_a_print_outside_the_plan_that_ends_early_only_leaves_the_wait_for_the_night(
    session: Session,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    planned: str,
    hours: int,
    starts: str,
) -> None:
    scene = label_prints(session, monkeypatch)
    [label] = printer.unsettled_prints(session)
    first_plate_starts(scene, planned, hours=hours)
    keep_moment(session, SaidMoment.ENDS, label.attempt_id, at("2026-01-15 18:40"))
    scene.set_clock("2026-01-15 18:45")

    assert times_of(now_for(session).runs[0].starts_at) == starts


def test_a_night_after_a_print_outside_the_plan_is_still_waited_for(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """3 h end before the night from now on, but not from the end of the label at 21:00."""
    scene = label_prints(session, monkeypatch)
    [label] = printer.unsettled_prints(session)
    keep_moment(session, SaidMoment.ENDS, label.attempt_id, at("2026-01-15 21:00"))
    first_plate_starts(scene, "2026-01-16 07:15", hours=3)

    accepted = now_for(session)
    scene.set_clock("2026-01-15 21:05")
    label_is_over = now_for(session)
    # Confirmed with its grams, it isn't an open print any more.
    row = session.get_one(Attempt, label.attempt_id)
    row.state = AttemptState.SUCCEEDED
    row.ended_by = at("2026-01-15 21:00")
    row.owner_result = OwnerResult.GOOD
    row.usage_confirmed = row.settlement_complete = True
    session.flush()
    label_is_settled = now_for(session)

    assert printer.unsettled_prints(session) == []

    for found in (accepted, label_is_over, label_is_settled):
        assert times_of(found.runs[0].starts_at) == "Fri 07:15"
        assert times_of(found.runs[0].ends_at) == "Fri 10:15"


def test_on_saturday_evening_the_finished_plates_have_their_real_times(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 25."""
    scene = saturday_evening(session, monkeypatch)
    found = now_for(session)
    by_number = dict(zip(order_of(scene, found), found.runs, strict=True))

    assert [number for number, one in by_number.items() if one.has_ended] == [
        "01",
        "02",
        "10",
        "04",
    ]
    assert by_number["03"].has_started
    assert times_of(by_number["03"].ends_at) == "Sat 20:57"
    assert found.end_known_from is EndKnownFrom.ESTIMATE
    assert times_of(by_number["11"].starts_at) == "Sat 21:12"
    assert times_of(found.last_print_ends_at) == "Mon 09:49"


def test_a_visit_that_was_missed_moves_the_plan_to_the_next_one(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 31."""
    scene = saturday_evening(session, monkeypatch)
    scene.set_clock("2026-01-17 23:00")

    found = now_for(session)

    assert times_of(run_of(scene, "11").starts_at) == "Sun 09:15"
    assert times_of(found.last_print_ends_at) == "Tue 09:49"


def test_a_print_before_the_next_plate_delays_the_plan(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 38: the sleeve of 52 min on Saturday at 20:57."""
    saturday_evening(session, monkeypatch)

    found = forecast(session, first=[ExtraPrint(52 * 60)])

    assert found is not None
    assert times_of(found.last_print_ends_at) == "Mon 20:49"
    assert len(found.runs) == len(MAIN_PLATES)


def test_a_plate_that_starts_out_of_order_takes_the_current_place(scene: PlannerScene) -> None:
    scene.set_clock("2026-01-16 07:20")
    scene.start("10")

    found = now_for(scene.session)

    assert order_of(scene, found)[:4] == ["10", "01", "02", "04"]
    assert [one.place for one in found.runs[:4]] == [1, 2, 3, 4]


def test_a_print_that_was_written_down_is_over_at_its_estimate(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = saturday_evening(session, monkeypatch)
    scene.set_clock("2026-01-17 21:00")

    one = run_of(scene, "03")

    assert (one.has_ended, times_of(one.ends_at)) == (True, "Sat 20:57")
    assert times_of(run_of(scene, "11").starts_at) == "Sat 21:15"


def test_reading_the_forecast_twice_gives_the_same(scene: PlannerScene) -> None:
    assert now_for(scene.session) == now_for(scene.session)


def test_a_sample_plan_beside_another_source_keeps_its_dates(
    scene: PlannerScene, monkeypatch: pytest.MonkeyPatch
) -> None:
    planned = now_for(scene.session)
    follow(monkeypatch, is_demo=False)
    found = now_for(scene.session)

    assert [one.starts_at for one in found.runs] == [one.starts_at for one in planned.runs]
    assert found.visits == planned.visits
    assert found.latest_arrival_at is None


def test_the_plan_walked_from_plate_to_plate_keeps_its_end(scene: PlannerScene) -> None:
    """Every real start and confirmation of the design, with Test clip first."""
    for number in ("01", "02", "10", "04", "03", "11", "05", "07", "08", "06", "09"):
        scene.set_clock(_end_of(number))
        scene.finish(number, result=OwnerResult.GOOD)
        found = now_for(scene.session)
        assert times_of(found.last_print_ends_at) == "Mon 09:49", number

    assert found.visits == ()
    assert all(one.has_ended for one in found.runs)


def _end_of(number: str) -> str:
    ends_at = at(STARTED[number]) + timedelta(seconds=(BY_NUMBER[number].duration_s or 0) + 60)

    return f"{ends_at.astimezone(at('2026-01-15').tzinfo):%Y-%m-%d %H:%M}"
