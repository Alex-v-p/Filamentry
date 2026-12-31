"""What the accepted plan tells, through the real alerts (docs/design/D7.md, "Kinds")."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.alerts import inbox
from filamentry.alerts.contracts import AlertCategory
from filamentry.alerts.models import Incident
from filamentry.demo.data import at
from filamentry.planner import marks, plan_alerts, plan_store, reminders
from filamentry.planner.follow import round as follow_round
from filamentry.planner.follow.forecast import forecast
from filamentry.planner.schemas_follow import MarkedView, StartSpool
from filamentry.printer.models import Attempt
from tests.filament_scene import follow
from tests.planner_scene import PlannerScene, accepted_plan, saturday_evening
from tests.test_planner_follow_page import accept_again, weigh, with_nut_holder_left_out

pytestmark = pytest.mark.postgres

FAR_FUTURE = datetime.fromisoformat("2100-01-01T00:00:00+00:00")


def incidents(session: Session, category: AlertCategory) -> list[Incident]:
    return list(
        session.scalars(select(Incident).where(Incident.category == category).order_by(Incident.id))
    )


def tell(scene: PlannerScene, clock: str) -> None:
    """What the worker does every minute."""
    scene.set_clock(clock)
    found = forecast(scene.session)
    assert found is not None
    plan_alerts.report_plan(scene.session, found)


# --- Reminders ------------------------------------------------------------------------------------


def mark_10_started(scene: PlannerScene) -> MarkedView:
    return marks.mark_started(
        scene.session,
        OWNER,
        scene.runs["10"],
        started_at=at("2026-01-16 07:15"),
        spools=[StartSpool(channel=1, spool_id=scene.spools["Black C"])],
    )


def test_a_reminder_that_was_withdrawn_comes_again_as_news(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-16 07:20")
    scene.finish("01")
    scene.finish("02")
    marked = mark_10_started(scene)
    reminders.add_reminder(session, OWNER, None, scene.spools["Black C"], run_id=scene.runs["10"])
    scene.set_clock("2026-01-17 07:00")

    for minute in ("07:00", "07:01"):
        reminders.follow_reminders(session, at(f"2026-01-17 {minute}"))

    [first] = incidents(session, AlertCategory.LOW_STOCK)
    assert (first.title, first.attempt_id) == ("Weigh Black C B-06 now", marked.attempt_id)
    assert first.resolved_at is None

    marks.undo_mark(session, OWNER, marked.event_id)
    reminders.follow_reminders(session, at("2026-01-17 07:02"))
    assert first.resolved_at == at("2026-01-17 07:02")
    assert first.detail == "This reminder was taken back."

    again = mark_10_started(scene)
    reminders.follow_reminders(session, at("2026-01-17 07:03"))
    _, second = incidents(session, AlertCategory.LOW_STOCK)
    assert (second.attempt_id, second.resolved_at) == (again.attempt_id, None)
    assert second.handled_at is None


# --- Filament -------------------------------------------------------------------------------------


def test_a_short_spool_is_one_alert_with_its_plates_until_it_fits(
    session: Session,
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-15 18:06")
    weigh(scene, "Black C", "160")
    session.commit()

    for _ in range(2):
        follow_round.follow_plan(session_factory)

    session.expire_all()
    [short] = incidents(session, AlertCategory.LOW_STOCK)
    assert short.title == "Black C B-06 is 2 g short"
    assert [plate["id"] for plate in short.evidence["plates"]] == [str(scene.runs["10"])]
    assert (short.resolved_at, short.simulated) == (None, True)

    scene.set_clock("2026-01-15 18:10")
    weigh(scene, "Black C", "170")
    tell(scene, "2026-01-15 18:11")
    assert short.resolved_at == at("2026-01-15 18:11")
    assert short.title == "Black C B-06 has enough again"


def test_a_spool_that_the_new_plan_leaves_alone_is_not_short_any_more(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-15 18:06")
    weigh(scene, "Black C", "160")
    tell(scene, "2026-01-15 18:07")
    [short] = incidents(session, AlertCategory.LOW_STOCK)
    plan = plan_store.accepted_plan(session)
    assert plan is not None
    [plate_10] = [run for run in plan.runs if run.run_id == scene.runs["10"]]
    other_spool = replace(plate_10.lines[0], spool_id=scene.spools["Black D"])
    accept_again(scene, replace(plate_10, lines=(other_spool,)))
    tell(scene, "2026-01-15 18:08")

    assert short.resolved_at == at("2026-01-15 18:08")


# --- Visits ---------------------------------------------------------------------------------------


def starts_later(scene: PlannerScene, attempt: Attempt, minutes: float) -> None:
    assert attempt.started_at is not None
    attempt.started_at += timedelta(minutes=minutes)
    scene.session.flush()


def rail_prints(session: Session, monkeypatch: pytest.MonkeyPatch) -> tuple[PlannerScene, Attempt]:
    """Saturday 19:00. The rail prints until 20:57, and its swap is planned before 23:00."""
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-17 19:00")

    for number in ("01", "02", "10", "04"):
        scene.finish(number)

    return scene, scene.start("03")


def test_a_print_that_ends_outside_the_hours_is_one_alert_however_it_moves(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene, rail = rail_prints(session, monkeypatch)
    tell(scene, "2026-01-17 19:01")
    assert incidents(session, AlertCategory.FINISH_SHIFTED) == []

    starts_later(scene, rail, 180)
    tell(scene, "2026-01-17 22:00")
    [moved] = incidents(session, AlertCategory.FINISH_SHIFTED)
    assert (moved.attempt_id, moved.simulated) == (rail.id, True)
    assert moved.title == "First rail pair now ends at 23:55"
    inbox.mark_all_seen(session, OWNER, as_of=FAR_FUTURE)

    for clock, minutes in (("22:01", 1), ("22:02", 2)):
        starts_later(scene, rail, minutes)
        tell(scene, f"2026-01-17 {clock}")

    assert [one.id for one in incidents(session, AlertCategory.FINISH_SHIFTED)] == [moved.id]
    assert moved.title == "First rail pair now ends at 23:55"
    assert inbox.new_count(session) == 0
    assert incidents(session, AlertCategory.VISIT_MOVED) == []

    starts_later(scene, rail, -90)
    tell(scene, "2026-01-17 22:03")
    assert moved.resolved_at == at("2026-01-17 22:03")
    assert moved.detail.endswith("Your plan works.")


def test_a_print_that_ends_before_the_planned_visit_is_no_news(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Frame should end on Saturday at 18:08. When it ends in the night it waits on the bed."""
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-16 22:00")

    for number in ("01", "02", "10"):
        scene.finish(number)

    frame = scene.start("04")
    starts_later(scene, frame, -14 * 60)
    tell(scene, "2026-01-16 22:01")

    assert incidents(session, AlertCategory.FINISH_SHIFTED) == []


def test_a_missed_visit_closes_once_the_plate_prints(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Upper panel had to start on Saturday evening, and nobody was there."""
    monkeypatch.setattr(
        "filamentry.activity.sentences.utc_now", lambda: datetime(2026, 1, 17, tzinfo=UTC)
    )
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-17 23:30")

    for number in ("01", "02", "10", "04", "03"):
        scene.finish(number)

    for clock in ("23:30", "23:31"):
        tell(scene, f"2026-01-17 {clock}")

    [missed] = incidents(session, AlertCategory.VISIT_MOVED)
    assert missed.title == "You are now needed at Sun 18 Jan, 09:00"
    assert missed.resolved_at is None

    scene.start("11")
    tell(scene, "2026-01-17 23:40")
    assert missed.resolved_at == at("2026-01-17 23:40")


# --- Room, and the sample plan --------------------------------------------------------------------


def test_room_in_a_sample_plan_is_a_sample_alert(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)
    with_nut_holder_left_out(scene)
    scene.set_clock("2026-01-15 18:06")
    weigh(scene, "White", "1000")

    for clock in ("18:07", "18:08"):
        tell(scene, f"2026-01-15 {clock}")

    [room] = [
        one
        for one in incidents(session, AlertCategory.LOW_STOCK)
        if one.title == "There is room in your plan"
    ]
    assert (room.subject_id, room.simulated) == (scene.plates["12"], True)


def test_a_sample_plan_never_alerts_beside_an_own_printer(
    session: Session,
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its plate would be short, its visit was long ago, and its reminder is due."""
    scene = saturday_evening(session, monkeypatch)
    reminders.add_reminder(session, OWNER, None, scene.spools["White"], run_id=scene.runs["04"])
    scene.set_clock("2026-01-17 19:05")
    weigh(scene, "Black D", "100")
    follow(monkeypatch)
    session.commit()

    for _ in range(2):
        follow_round.follow_plan(session_factory)

    session.expire_all()
    assert session.scalars(select(Incident)).all() == []
