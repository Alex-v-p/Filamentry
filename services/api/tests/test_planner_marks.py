"""What the owner says about prints of the plan. Nothing here starts one."""

from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.demo.data import at
from filamentry.planner import marks, plan_alerts, reminders
from filamentry.planner.follow import round as follow_round
from filamentry.planner.follow.forecast import forecast
from filamentry.planner.follow.page import read_page
from filamentry.planner.plan_models import ReminderRow, SeenNoteRow
from filamentry.planner.schemas_calculate import CalculationRequest
from filamentry.planner.schemas_follow import PanelCode
from filamentry.printer import service as printer
from filamentry.printer.models import Attempt
from filamentry.spools import service as spools
from tests.planner_scene import (
    PlannerScene,
    accepted_plan,
    label_prints,
    plate_06_failed,
    saturday_evening,
    times_of,
)
from tests.test_planner_follow_page import weigh, with_nut_holder_left_out

pytestmark = pytest.mark.postgres
PLANNER = "/api/v1/planner"


@pytest.fixture
def scene(session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> PlannerScene:
    """Friday morning: 01 and 02 are printed, and Lower panel is next."""
    made = accepted_plan(session, monkeypatch)
    made.set_clock("2026-01-16 07:20")
    made.finish("01")
    made.finish("02")
    session.commit()

    return made


def start(scene: PlannerScene, number: str, spool: str, started: str) -> dict[str, object]:
    return {
        "started_at": at(started).isoformat(),
        "spools": [{"channel": 1, "spool_id": str(scene.spools[spool])}],
    }


# --- "Mark as started" ----------------------------------------------------------------------------


def test_the_form_offers_the_planned_spool_first(scene: PlannerScene) -> None:
    facts = marks.start_facts(scene.session, scene.runs["10"])

    assert facts.can_start
    assert (facts.spools[0].spool.label, facts.spools[0].is_planned) == ("Black C", True)
    # White isn't a spool for this plate.
    assert {one.spool.label for one in facts.spools} == {
        "Black A",
        "Black B",
        "Black C",
        "Black D",
    }
    assert times_of(facts.earliest_at) == "Fri 01:02"


def test_a_plate_that_was_started_is_a_print_and_moves_the_times(
    scene: PlannerScene, client: TestClient
) -> None:
    url = f"{PLANNER}/runs/{scene.runs['10']}/started"
    body = start(scene, "10", "Black C", "2026-01-16 07:15")
    key = {"Idempotency-Key": str(uuid4())}
    first = client.post(url, json=body, headers=key)
    again = client.post(url, json=body, headers=key)
    other_key = client.post(url, json=body)
    scene.session.expire_all()
    found = forecast(scene.session)

    assert first.status_code == 201, first.text
    assert again.json() == first.json()
    assert (other_key.status_code, other_key.json()["code"]) == (409, "already_started")
    assert found is not None
    [started] = [one for one in found.runs if one.run_id == scene.runs["10"]]
    assert (started.has_started, times_of(started.starts_at)) == (True, "Fri 07:15")
    assert scene.amounts("Black C")[1] == 162


def test_another_spool_is_held_at_once_and_the_planned_one_stays_reserved(
    scene: PlannerScene, client: TestClient
) -> None:
    """Criterion 48: Upper panel then falls short on Black D."""
    answer = client.post(
        f"{PLANNER}/runs/{scene.runs['10']}/started",
        json=start(scene, "10", "Black D", "2026-01-16 07:15"),
    )
    scene.session.expire_all()
    page = read_page(scene.session)

    assert answer.status_code == 201, answer.text
    assert scene.amounts("Black C")[1] == 162
    assert scene.amounts("Black D")[1] == 158 + 162
    assert page.panel is not None
    assert page.panel.code is PanelCode.CHANGE_AFTER_WEIGHING
    assert [plate.number for plate in page.panel.plates] == ["11"]


@pytest.mark.parametrize(
    ("spool", "started", "code"),
    [
        ("White", "2026-01-16 07:15", "other_filament"),
        ("Black C", "2026-01-16 09:00", "in_the_future"),
        ("Black C", "2026-01-16 00:30", "before_last_print_ended"),
    ],
)
def test_a_start_that_cant_be_true_is_refused(
    scene: PlannerScene, client: TestClient, spool: str, started: str, code: str
) -> None:
    answer = client.post(
        f"{PLANNER}/runs/{scene.runs['10']}/started", json=start(scene, "10", spool, started)
    )

    assert (answer.status_code, answer.json()["code"]) == (400, code)
    assert printer.attempts_for_runs(scene.session, [scene.runs["10"]]) == []


def test_there_are_never_two_running_prints(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = saturday_evening(session, monkeypatch)
    facts = marks.start_facts(session, scene.runs["11"])
    session.commit()
    answer = client.post(
        f"{PLANNER}/runs/{scene.runs['11']}/started",
        json=start(scene, "11", "Black D", "2026-01-17 18:59"),
    )

    assert (facts.can_start, facts.why_not) == (False, "already_printing")
    assert facts.busy_with is not None
    assert (answer.status_code, answer.json()["code"]) == (409, "already_printing")


def test_undo_of_a_start_puts_the_plate_back(scene: PlannerScene) -> None:
    session = scene.session
    marked = marks.mark_started(
        session,
        OWNER,
        scene.runs["10"],
        started_at=at("2026-01-16 07:15"),
        spools=[marks.StartSpool(channel=1, spool_id=scene.spools["Black D"])],
    )
    marks.undo_mark(session, OWNER, marked.event_id)
    session.expire_all()

    assert printer.attempts_for_runs(session, [scene.runs["10"]]) == []
    assert (scene.amounts("Black C")[1], scene.amounts("Black D")[1]) == (162, 158)


# --- A print outside the plan ---------------------------------------------------------------------


def the_label(session: Session) -> UUID:
    [label] = printer.unsettled_prints(session)

    return label.attempt_id


def test_a_print_is_left_outside_once_and_that_can_be_undone(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    label_prints(session, monkeypatch)
    label = the_label(session)
    session.commit()
    ends = {"ends_at": at("2026-01-15 19:01").isoformat()}
    too_early = {"ends_at": at("2026-01-15 18:10").isoformat()}

    assert client.post(f"{PLANNER}/prints/{label}/ends", json=too_early).status_code == 400
    assert client.post(f"{PLANNER}/prints/{label}/ends", json=ends).json()["event_id"]
    assert client.post(f"{PLANNER}/prints/{label}/ends", json=ends).json()["event_id"] is None
    session.expire_all()
    asked = read_page(session).panel
    left = client.post(f"{PLANNER}/prints/{label}/outside").json()["event_id"]
    again = client.post(f"{PLANNER}/prints/{label}/outside").json()["event_id"]
    session.expire_all()
    silent = read_page(session)
    marks.undo_mark(session, OWNER, UUID(left))
    back = read_page(session).panel

    assert asked is not None and back is not None
    assert asked.code is PanelCode.PRINT_OUTSIDE
    assert again is None
    assert silent.panel is None
    assert silent.headline is not None
    assert times_of(silent.headline.at) == "Thu 19:01"
    assert back.code is PanelCode.PRINT_OUTSIDE


def test_a_print_that_is_one_of_the_plates_is_linked(scene: PlannerScene) -> None:
    session = scene.session
    from filamentry.printer import attempts
    from filamentry.printer.attempts import NewAttempt
    from filamentry.printer.contracts import AttemptState

    printed = attempts.log(
        session,
        OWNER,
        NewAttempt(
            AttemptState.RUNNING,
            plate_id=scene.plates["10"],
            started_at=at("2026-01-16 07:15"),
        ),
        str(uuid4()),
    )
    marks.link_print(session, OWNER, printed.id, scene.runs["10"])
    found = forecast(session)

    assert found is not None
    assert next(one for one in found.runs if one.run_id == scene.runs["10"]).has_started


# --- Room, and reminders --------------------------------------------------------------------------


def test_a_plate_that_is_kept_out_stays_out_and_asks_no_more(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)
    with_nut_holder_left_out(scene)
    session.commit()
    url = f"{PLANNER}/runs/{scene.runs['12']}/keep-out"
    first = client.post(url).json()["event_id"]
    again = client.post(url).json()["event_id"]
    in_plan = client.post(f"{PLANNER}/runs/{scene.runs['10']}/keep-out")
    session.expire_all()
    page = client.get(f"{PLANNER}/plates?filter=left_out").json()

    assert first is not None
    assert again is None
    assert in_plan.status_code == 409
    assert page["items"][0]["status"] == "left_out_by_you"


def test_a_reminder_comes_when_the_print_has_ended_and_goes_after_a_weighing(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = saturday_evening(session, monkeypatch)
    [frame] = printer.attempts_for_runs(session, [scene.runs["04"]])
    [rail] = printer.attempts_for_runs(session, [scene.runs["03"]])
    white = scene.spools["White"]
    one = reminders.add_reminder(session, OWNER, rail.attempt_id, white)
    same = reminders.add_reminder(session, OWNER, rail.attempt_id, white)
    reminders.follow_reminders(session, at("2026-01-17 19:00"))
    row = session.get_one(ReminderRow, one.reminder_id)
    before = row.raised_at

    scene.set_clock("2026-01-17 21:00")
    reminders.follow_reminders(session, at("2026-01-17 21:00"))
    raised, done = row.raised_at, row.done_at
    scene.set_clock("2026-01-17 21:05")
    weigh(scene, "White", "200")
    reminders.follow_reminders(session, at("2026-01-17 21:05"))

    assert same == one
    assert (before, done) == (None, None)
    assert raised is not None
    assert row.done_how == "weighed"
    assert frame.attempt_id != rail.attempt_id


# --- By itself ------------------------------------------------------------------------------------


def test_after_a_failure_a_plan_is_calculated_once(
    session: Session,
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Criterion 12. The accepted plan stays as it is."""
    scene = plate_06_failed(session, monkeypatch)
    session.commit()
    asked: list[CalculationRequest] = []
    monkeypatch.setattr(follow_round, "start_calculation", lambda _, request: asked.append(request))
    monkeypatch.setattr(follow_round, "finish_if_done", lambda *_: False)
    follow_round.follow_plan(session_factory)
    follow_round.follow_plan(session_factory)

    assert [(one.cause, one.plate_id) for one in asked] == [("print_failed", scene.plates["06"])]
    session.expire_all()
    found = forecast(session)
    assert found is not None
    assert found.plan_id == scene.plan_id


def test_without_the_calculation_nothing_is_forgotten(
    session: Session,
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A step that can't be done is done later: it leaves no mark that it was."""
    from filamentry.planner.not_built import not_built

    plate_06_failed(session, monkeypatch)
    session.commit()
    monkeypatch.setattr(follow_round, "start_calculation", lambda *_: not_built())
    follow_round.follow_plan(session_factory)

    assert session.scalar(select(func.count()).select_from(SeenNoteRow)) == 0


def test_a_short_spool_is_told_with_its_plates_and_closed_when_it_fits(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    told: list[tuple[str, Decimal]] = []
    fits: list[UUID] = []

    class Heard(plan_alerts._NotConnected):
        def report_short_spool(self, session, about, short_g, plates, observed_at):  # type: ignore[no-untyped-def]
            told.append((about.name, short_g))

        def spool_fits_again(self, session, spool_id, at):  # type: ignore[no-untyped-def]
            fits.append(spool_id)

    monkeypatch.setattr(plan_alerts, "_alerts", Heard())
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-15 18:06")
    weigh(scene, "Black C", "160")
    found = forecast(session)
    assert found is not None
    plan_alerts.report_plan(session, found)

    assert told == [("Black C", Decimal(2))]
    assert scene.spools["White"] in fits
    assert scene.spools["Black C"] not in fits


def test_the_next_plate_is_linked_by_the_name_of_its_file_and_no_other(
    session: Session,
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    linked: list[tuple[UUID, UUID]] = []
    monkeypatch.setattr(
        printer,
        "link_by_itself",
        lambda _, attempt_id, plate_id, run_id: linked.append((attempt_id, run_id)) or True,
    )
    scene = label_prints(session, monkeypatch)
    label = session.get_one(Attempt, the_label(session))
    session.commit()
    follow_round.follow_plan(session_factory)
    before = list(linked)
    label.label = "01_Clip and sleeve tests.gcode"
    session.commit()
    follow_round.follow_plan(session_factory)

    assert before == []
    assert linked == [(label.id, scene.runs["01"])]
    assert spools.list_stock(session)
