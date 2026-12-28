"""The owner's own plan when the printer source changes (docs/design/D9.md, "Which clock")."""

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertCategory, VisitForecast
from filamentry.alerts.models import Incident
from filamentry.demo import removal
from filamentry.demo.data import at
from filamentry.demo.seed import NOTHING_MADE
from filamentry.demo.state import mark_loaded
from filamentry.library.models import Model
from filamentry.planner import plan_store
from filamentry.planner import service as planner
from filamentry.planner.accepting import accept as accepting
from filamentry.planner.calculating import previews
from filamentry.planner.follow import round as follow_round
from filamentry.planner.follow.page import read_page
from filamentry.planner.follow.plan_clock import PlanClock, clock_of_plan, with_clock
from filamentry.planner.models import RunRow
from filamentry.planner.plan_contracts import CauseCode, PlanState
from filamentry.planner.plan_models import PlanRow, PlanRunRow
from filamentry.planner.versions import list_versions, read_version
from filamentry.printer.contracts import SourceKind
from filamentry.spools.models import ReservationRow, Spool
from tests.filament_scene import follow
from tests.planner_scene import PlannerScene, accepted_plan, open_project
from tests.test_demo_plan import accept, own_thing
from tests.test_planner_accept_support import new_desk
from tests.test_planner_accept_undo import undo
from tests.test_planner_builds_support import enclosure_with_parts
from tests.test_planner_calculate_support import PLANNER, add_model, calculate, reservations

pytestmark = pytest.mark.postgres
type Factory = sessionmaker[Session]

# From the recording to a day on which the owner made his plan.
_LATER = timedelta(days=347)
_ACCEPTED_AT: datetime = at("2026-01-15 18:00") + _LATER


@pytest.fixture
def own_plan(session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> PlannerScene:
    """The plan of the design for the owner's own prints and spools, while the recorded demo is
    the source. What it was made with is up to the test."""
    scene = accepted_plan(session, monkeypatch)
    session.execute(update(Spool).values(simulated=False))
    session.execute(update(ReservationRow).values(simulated=False))

    for table in (PlanRow, PlanRunRow, RunRow):
        session.execute(update(table).values(is_demo=False))

    session.commit()
    session.expire_all()

    return scene


def runs_of(session: Session) -> list[PlanRunRow]:
    return list(session.scalars(select(PlanRunRow).order_by(PlanRunRow.id)))


def made_on(scene: PlannerScene, clock: PlanClock, *, is_written_down: bool = True) -> None:
    """The real plan is of another day than the recording, as it always is. Accepting has the real
    time on both. ``is_written_down`` False: a plan from before its clock was stored with it."""
    session = scene.session

    if clock is PlanClock.REAL:
        plan = session.get_one(PlanRow, scene.plan_id)
        of_plan = ("last_print_ends_at", "off_bed_at")
        of_run = ("starts_at", "ends_at", "off_bed_at")

        for row, names in ((plan, of_plan), *((one, of_run) for one in runs_of(session))):
            for name in names:
                setattr(row, name, getattr(row, name) + _LATER)

        session.flush()

    facts = {"clock": clock.value} if is_written_down else {}
    causes = [{"code": CauseCode.FIRST_PLAN, "facts": facts}]
    session.execute(update(PlanRow).values(causes=causes, accepted_at=_ACCEPTED_AT))
    session.commit()
    session.expire_all()


def stored(session: Session) -> list[tuple[Any, ...]]:
    """What the plan is, as it stands in the database."""
    return [(one.run_id, one.place, one.starts_at, one.ends_at) for one in runs_of(session)]


def open_visits(session: Session) -> list[Incident]:
    return list(
        session.scalars(
            select(Incident).where(
                Incident.category == AlertCategory.VISIT_MOVED, Incident.resolved_at.is_(None)
            )
        )
    )


@pytest.mark.parametrize("is_written_down", [True, False])
@pytest.mark.parametrize(
    ("clock", "is_demo_now"), [(PlanClock.REAL, True), (PlanClock.RECORDING, False)]
)
def test_a_plan_of_another_source_keeps_its_dates_and_asks_nothing_about_time(
    own_plan: PlannerScene,
    session_factory: Factory,
    monkeypatch: pytest.MonkeyPatch,
    clock: PlanClock,
    is_demo_now: bool,
    is_written_down: bool,
) -> None:
    session = own_plan.session
    made_on(own_plan, clock, is_written_down=is_written_down)
    before, held = stored(session), reservations(session)
    last_end = session.get_one(PlanRow, own_plan.plan_id).last_print_ends_at

    if not is_demo_now:
        follow(monkeypatch, is_demo=False)

    page = read_page(session)

    # Without a headline an own plan needs a new one, which the page says.
    assert (page.is_demo, page.headline, page.panel) == (False, None, None)
    assert page.totals is not None
    assert page.totals.last_print_ends_at == last_end
    # From now on one clock to an end on the other there is no time to wait.
    assert page.totals.waiting_s is None

    session.commit()
    follow_round.follow_plan(session_factory)
    session.expire_all()

    assert open_visits(session) == []
    assert (stored(session), reservations(session)) == (before, held)


@pytest.mark.parametrize("is_written_down", [True, False])
@pytest.mark.parametrize("clock", list(PlanClock))
def test_a_plan_of_this_source_is_followed(
    own_plan: PlannerScene,
    monkeypatch: pytest.MonkeyPatch,
    clock: PlanClock,
    is_written_down: bool,
) -> None:
    made_on(own_plan, clock, is_written_down=is_written_down)

    if clock is PlanClock.REAL:
        follow(monkeypatch, is_demo=False)

    page = read_page(own_plan.session)

    assert page.headline is not None
    assert page.totals is not None and page.totals.waiting_s is not None


def test_a_plan_accepted_just_after_its_first_start_is_not_of_the_recording(
    own_plan: PlannerScene,
) -> None:
    """Accepting comes some seconds after the look at the clock."""
    made_on(own_plan, PlanClock.REAL, is_written_down=False)
    first_start = runs_of(own_plan.session)[0].starts_at
    assert first_start is not None
    own_plan.session.execute(
        update(PlanRow).values(accepted_at=first_start + timedelta(seconds=10))
    )
    own_plan.session.commit()
    plan = plan_store.accepted_plan(own_plan.session)

    assert plan is not None and clock_of_plan(plan) is PlanClock.REAL


def test_a_plan_without_a_known_source_goes_on_as_before(own_plan: PlannerScene) -> None:
    """Without times nothing says on which clock it was made."""
    own_plan.session.execute(
        update(PlanRunRow).values(starts_at=None, ends_at=None, off_bed_at=None)
    )
    own_plan.session.commit()
    own_plan.session.expire_all()
    plan = plan_store.accepted_plan(own_plan.session)

    assert plan is not None and clock_of_plan(plan) is None
    assert read_page(own_plan.session).headline is not None


def test_own_spools_are_not_to_be_loaded_in_the_slots_of_the_sample_printer(
    own_plan: PlannerScene,
) -> None:
    made_on(own_plan, PlanClock.RECORDING)
    page = read_page(own_plan.session)
    lines = [line for visit in page.visits for step in visit.steps for line in step.lines]

    assert lines
    assert all(line.spool is not None for line in lines)
    assert all((line.slot, line.takes_out) == (None, None) for line in lines)
    assert page.totals is not None and page.totals.spool_loads is None


def test_the_new_plan_never_compares_the_times_of_two_clocks(
    own_plan: PlannerScene, client: TestClient, session_factory: Factory
) -> None:
    session = own_plan.session
    made_on(own_plan, PlanClock.REAL)
    held = reservations(session)

    done = calculate(client, session_factory, cause="calculated_again")
    assert done["outcome"] == "new_plan", done
    answer = client.get(f"{PLANNER}/proposals/{done['proposal_id']}")
    proposal = answer.json()

    assert proposal["changed"] == []
    assert proposal["can_accept"] is True
    assert proposal["ends_later_s"] is None
    assert "earlier" not in proposal["headline"]
    assert proposal["headline"].startswith("The last print ends ")
    assert "another clock" in proposal["why"][0]
    assert proposal["causes"][0]["facts"]["compares_two_clocks"] is True
    assert all(
        move["place_before"] != move["place_now"] or move["spools_before"] != move["spools_now"]
        for move in proposal["moves"]
    )

    # Nor what to load where an own spool can't go.
    lines = [line for row in proposal["rows"] for line in row["lines"]]
    steps = [line for one in proposal["visits"] for step in one["steps"] for line in step["lines"]]
    assert lines and steps
    assert {line["slot"] for line in (*lines, *steps)} == {None}
    assert proposal["totals"]["spool_loads"] is None

    session.expire_all()
    new = plan_store.open_proposal(session)
    assert new is not None and clock_of_plan(new) is PlanClock.RECORDING
    assert reservations(session) == held


def test_a_change_that_is_accepted_at_once_says_that_its_times_are_not_compared(
    own_plan: PlannerScene,
) -> None:
    """Such as after weighing a spool: there is no proposal in between."""
    session = own_plan.session
    made_on(own_plan, PlanClock.REAL)
    offer = previews.preview_now(session).offer
    assert offer is not None

    accepted = accepting.accept_change(session, OWNER, offer)
    version = read_version(session, accepted.plan_id)

    assert version.is_first is False
    assert version.causes[0].facts["compares_two_clocks"] is True


def test_what_starts_now_has_an_unknown_effect_on_a_plan_of_another_source(
    own_plan: PlannerScene, client: TestClient
) -> None:
    made_on(own_plan, PlanClock.REAL)
    add_model(own_plan, "Cable clip", "2", 5)
    session = own_plan.session
    # The spools of the scene are the owner's, so his plate it is.
    session.execute(update(Model).values(is_demo=False))
    session.commit()
    view = client.get(f"{PLANNER}/start-now", params={"back": "22:00", "limit": 50}).json()
    [clip] = [one for one in view["fits"] if one["name"] == "Cable clip"]

    # Without a number, as for every delay that nobody knows.
    assert (clip["effect"], clip["delays_plan_s"]) == ("delays_plan", None)
    assert (clip["plan_ends_before_at"], clip["plan_ends_now_at"]) == (None, None)


def test_an_open_proposal_of_another_source_is_calculated_again(
    own_plan: PlannerScene,
    client: TestClient,
    session_factory: Factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made_on(own_plan, PlanClock.REAL)
    done = calculate(client, session_factory, cause="calculated_again")
    follow(monkeypatch, is_demo=False)
    proposal = client.get(f"{PLANNER}/proposals/{done['proposal_id']}").json()

    assert proposal["changed"] != []
    assert proposal["can_accept"] is False


def test_removing_the_demo_closes_the_visit_alert_of_an_own_plan_and_keeps_the_plan(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = open_project(session, monkeypatch)
    plan_id = accept(scene, own_thing(scene).run)
    alerts.report_visit(
        session,
        VisitForecast(
            visit_key=f"{plan_id}:last",
            window_start_at=at("2026-01-15 18:00"),
            window_end_at=at("2026-01-15 19:00"),
            needed_at=at("2026-01-15 19:30"),
            observed_at=at("2026-01-15 18:10"),
            printer_id=scene.printer.id,
            simulated=False,
        ),
    )
    assert len(open_visits(session)) == 1
    before, held = stored(session), reservations(session)
    mark_loaded(session, NOTHING_MADE, [])

    removal.remove(session, removal.preview(session).seen)

    assert open_visits(session) == []
    assert (stored(session), reservations(session)) == (before, held)
    plan = plan_store.accepted_plan(session)
    assert plan is not None and (plan.plan_id, plan.state) == (plan_id, PlanState.ACCEPTED)


def test_planning_a_model_is_not_told_as_a_print_that_started(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_project(session, monkeypatch)
    [added], _ = activity.list_events(
        session, ActivityFilter(actions=("project.started",)), limit=5
    )

    assert added.summary.startswith("Added NAS enclosure to your planning list")


def test_a_plan_that_is_open_again_after_undo_keeps_its_clock(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = new_desk(session, monkeypatch)
    causes = with_clock(desk.plan.causes, SourceKind.DEMO)
    proposal_id = desk.propose(replace(desk.plan, is_demo=False, causes=causes))

    undo(desk, desk.accept(proposal_id))
    copy = plan_store.open_proposal(session)

    assert copy is not None and clock_of_plan(copy) is PlanClock.RECORDING


# --- What stands outside the files of this slice --------------------------------------------------


@pytest.mark.xfail(strict=True, reason="w8 point 6: planner/builds/adding.py says 'Started'")
def test_adding_a_model_with_parts_is_not_told_as_a_print_that_started(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    enclosure_with_parts(session, monkeypatch).build()
    # The scene has a project of its own, which was added the other way.
    added, _ = activity.list_events(session, ActivityFilter(actions=("project.started",)), limit=5)

    assert len(added) == 2
    assert all("to your planning list" in one.summary for one in added)


@pytest.mark.xfail(strict=True, reason="w8 point 13b: planner/demo_plan.py turns it down")
def test_a_proposal_that_goes_with_the_demo_was_not_turned_down_by_the_owner(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = open_project(session, monkeypatch)
    own, sample = own_thing(scene).run, scene.new_plan().runs[0]
    accept(scene, own)
    plan = replace(scene.new_plan(), runs=(own, sample), is_demo=False)
    plan_store.store_proposal(session, plan, at("2026-01-15 18:05"))

    planner.remove_demo(session)
    versions, _ = list_versions(session, limit=24, offset=0)

    assert [one.state for one in versions] == [PlanState.ACCEPTED]
