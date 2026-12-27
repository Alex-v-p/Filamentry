"""What the owner says about prints of the plan. Nothing here starts one."""

from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.core.signals import Provenance
from filamentry.demo.data import at
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, NewPlate, PlateContent
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewRevision
from filamentry.planner import marks, plan_alerts, reminders
from filamentry.planner.follow import round as follow_round
from filamentry.planner.follow.forecast import forecast
from filamentry.planner.follow.page import read_page
from filamentry.planner.follow.reminded_prints import prints_waited_for
from filamentry.planner.models import ProjectRow, RunRow
from filamentry.planner.plan_contracts import PlanLine, PlanRun
from filamentry.planner.plan_models import ReminderRow, SeenNoteRow
from filamentry.planner.schemas_calculate import CalculationRequest
from filamentry.planner.schemas_follow import PanelCode, StartSpool
from filamentry.printer import attempts, print_acts
from filamentry.printer import service as printer
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptOrigin, AttemptState
from filamentry.printer.models import Attempt
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading, NewSpool, SpoolDescription
from tests.planner_scene import (
    PlannerScene,
    accepted_plan,
    label_prints,
    plate_06_failed,
    saturday_evening,
    times_of,
)
from tests.test_planner_follow_page import accept_again, weigh, with_nut_holder_left_out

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
    assert times_of(facts.earliest_at) == "Fri 01:01"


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

    assert (answer.status_code, answer.json()["code"]) == (422, code)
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
        spools=[StartSpool(channel=1, spool_id=scene.spools["Black D"])],
    )
    marks.undo_mark(session, OWNER, marked.event_id)
    session.expire_all()

    assert printer.attempts_for_runs(session, [scene.runs["10"]]) == []
    assert [scene.amounts(name)[1] for name in ("Black C", "Black D")] == [162, 158]


def test_an_own_print_beside_the_recorded_demo_has_two_clocks(scene: PlannerScene) -> None:
    """Criterion 66: the plan has the clock of the recording, and the print the real time."""
    session = scene.session
    made = library.create_model(session, OWNER, NewModel("Corner clip"))
    revision_id = library.add_revision(session, OWNER, NewRevision(made.part_id, "1"))
    plate_id = imports.create_plate(
        session,
        OWNER,
        NewPlate(
            model_id=made.model_id,
            name="Corner clip",
            contents=(PlateContent(revision_id, 1),),
            channels=(ChannelRequirement(1, "PLA", "Orange", None, Decimal(10)),),
            total_grams=Decimal(10),
            duration_s=3600,
            slicer_plate_id="1",
            provenance=Provenance.MANUAL,
        ),
    )
    spool_id = spools.add_spool(
        session,
        OWNER,
        NewSpool(
            SpoolDescription("Own orange", "PLA", colour_name="Orange"),
            NewReading(rough_net_g=Decimal(500)),
        ),
    )
    project = ProjectRow(model_id=made.model_id, sets=1)
    session.add(project)
    session.flush()
    row = RunRow(project_id=project.id, plate_id=plate_id, copy_number=1, is_demo=False)
    session.add(row)
    session.flush()
    accept_again(
        scene,
        PlanRun(
            run_id=row.id,
            plate_id=plate_id,
            project_id=project.id,
            copy_number=1,
            try_number=1,
            is_demo=False,
            place=12,
            duration_s=3600,
            lines=(PlanLine(1, spool_id, None, None, Decimal(10), Decimal(14)),),
        ),
    )
    marked = marks.mark_started(
        session,
        OWNER,
        row.id,
        started_at=at("2026-01-16 07:10"),
        spools=[StartSpool(channel=1, spool_id=spool_id)],
    )
    found = forecast(session)
    assert found is not None
    [started] = [one for one in found.runs if one.run_id == row.id]
    real_start = session.get_one(Attempt, marked.attempt_id).started_at

    assert (times_of(started.starts_at), times_of(started.ends_at)) == ("Fri 07:10", "Fri 08:10")
    assert times_of(found.runs[3].starts_at) == "Fri 18:15"
    assert real_start is not None
    assert utc_now() - real_start < timedelta(minutes=11)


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

    assert client.post(f"{PLANNER}/prints/{label}/ends", json=too_early).status_code == 422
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


class ReminderAlerts(plan_alerts._NotConnected):
    """What the alerts are told about reminders, in order."""

    def __init__(self) -> None:
        self.told: list[tuple[str, UUID]] = []

    def report_reminder(self, session, reminder_id, about, attempt_id, observed_at):  # type: ignore[no-untyped-def]
        self.told.append(("due", attempt_id))

    def reminder_done(self, session, reminder_id, how, at):  # type: ignore[no-untyped-def]
        self.told.append((how, reminder_id))

    def reminder_withdrawn(self, session, reminder_id, at):  # type: ignore[no-untyped-def]
        self.told.append(("withdrawn", reminder_id))


def test_a_reminder_waits_for_a_plate_that_has_not_started_and_can_be_taken_back(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ "Remind me after Frame", set while the plates before it are still to print."""
    alerts = ReminderAlerts()
    monkeypatch.setattr(plan_alerts, "_alerts", alerts)
    scene = accepted_plan(session, monkeypatch)
    plate_01 = str(scene.runs["01"])
    white = str(scene.spools["White"])
    by_plate = {"run_id": plate_01, "spool_id": white}
    session.commit()
    set_first = client.post(f"{PLANNER}/reminders", json=by_plate)
    set_again = client.post(f"{PLANNER}/reminders", json=by_plate)
    session.expire_all()
    reminders.follow_reminders(session, reminders.weighing_clock(session))
    told_before_the_start = list(alerts.told)

    scene.set_clock("2026-01-16 07:20")
    scene.finish("01")
    session.commit()
    [printed] = printer.attempts_for_runs(session, [scene.runs["01"]])
    by_attempt = client.post(
        f"{PLANNER}/reminders", json={"attempt_id": str(printed.attempt_id), "spool_id": white}
    )
    reminder_id = UUID(set_first.json()["reminder_id"])
    row = session.get_one(ReminderRow, reminder_id)

    assert set_first.status_code == 201, set_first.text
    assert set_again.json() == by_attempt.json() == set_first.json()
    assert (row.run_id, row.attempt_id) == (scene.runs["01"], None)
    assert told_before_the_start == []


def test_a_reminder_about_a_plate_comes_when_that_print_ends_and_undo_takes_its_alert(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    alerts = ReminderAlerts()
    monkeypatch.setattr(plan_alerts, "_alerts", alerts)
    scene = saturday_evening(session, monkeypatch)
    [rail] = printer.attempts_for_runs(session, [scene.runs["03"]])
    one = reminders.add_reminder(
        session, OWNER, None, scene.spools["White"], run_id=scene.runs["03"]
    )
    reminders.follow_reminders(session, at("2026-01-17 19:00"))
    told_while_it_prints = list(alerts.told)
    scene.set_clock("2026-01-17 21:00")
    reminders.follow_reminders(session, at("2026-01-17 21:00"))
    row = session.get_one(ReminderRow, one.reminder_id)
    attempt_of_the_line = prints_waited_for(session, [row])[row.id]
    session.commit()

    url = f"{PLANNER}/reminders/{one.reminder_id}/remove"
    removed = [client.post(url).status_code for _ in range(2)]
    session.expire_all()

    assert told_while_it_prints == []
    assert attempt_of_the_line == rail.attempt_id
    assert removed == [204, 204]
    assert alerts.told == [("due", rail.attempt_id), ("withdrawn", one.reminder_id)]
    assert session.scalar(select(func.count()).select_from(ReminderRow)) == 0


def test_a_due_reminder_waits_again_when_the_start_is_taken_back(
    scene: PlannerScene, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    alerts = ReminderAlerts()
    monkeypatch.setattr(plan_alerts, "_alerts", alerts)
    session = scene.session
    marked = marks.mark_started(
        session,
        OWNER,
        scene.runs["10"],
        started_at=at("2026-01-16 07:15"),
        spools=[StartSpool(channel=1, spool_id=scene.spools["Black C"])],
    )
    one = reminders.add_reminder(
        session, OWNER, None, scene.spools["Black C"], run_id=scene.runs["10"]
    )
    scene.set_clock("2026-01-17 07:00")
    reminders.follow_reminders(session, at("2026-01-17 07:00"))
    marks.undo_mark(session, OWNER, marked.event_id)
    reminders.follow_reminders(session, at("2026-01-17 07:01"))
    row = session.get_one(ReminderRow, one.reminder_id)

    assert alerts.told == [("due", marked.attempt_id), ("withdrawn", one.reminder_id)]
    assert (row.raised_at, row.done_at) == (None, None)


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

    plate_06_failed(session, monkeypatch)
    session.commit()

    def goes_wrong(*_: object) -> None:
        raise RuntimeError("not now")

    monkeypatch.setattr(follow_round, "start_calculation", goes_wrong)

    with pytest.raises(RuntimeError):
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

    def link(_: Session, attempt_id: UUID, __: UUID, run_id: UUID) -> bool:
        linked.append((attempt_id, run_id))

        return True

    monkeypatch.setattr(printer, "link_by_itself", link)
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


def the_label_named_as_plate_01(session: Session) -> Attempt:
    """The printer reported it, with the name of the next plate."""
    label = session.get_one(Attempt, the_label(session))
    label.origin = AttemptOrigin.OBSERVED
    label.label = "01_Clip and sleeve tests.gcode"
    session.commit()

    return label


def test_a_print_that_the_owner_unlinked_is_never_linked_again(
    session: Session,
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scene = label_prints(session, monkeypatch)
    label = the_label_named_as_plate_01(session)
    follow_round.follow_plan(session_factory)
    session.expire_all()
    linked_to = label.planned_run_id
    print_acts.unlink(session, OWNER, label.id, label.version)
    session.commit()
    follow_round.follow_plan(session_factory)
    follow_round.follow_plan(session_factory)
    session.expire_all()

    assert linked_to == scene.runs["01"]
    assert (label.planned_run_id, label.plate_id) == (None, None)


def test_a_print_that_was_left_out_of_the_plan_is_not_linked(
    session: Session,
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    label_prints(session, monkeypatch)
    label = the_label_named_as_plate_01(session)
    marks.leave_outside(session, OWNER, label.id)
    session.commit()
    follow_round.follow_plan(session_factory)
    session.expire_all()

    assert (label.planned_run_id, label.plate_id) == (None, None)
