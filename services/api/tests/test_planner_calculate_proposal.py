"""A proposal from the request to its page. It never reserves anything."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import JobCancelled, Lane, run_next_job
from filamentry.demo.data import at
from filamentry.modules import build_job_registry
from filamentry.planner import draft, plan_store
from filamentry.planner import service as planner
from filamentry.planner.calculating import requests, run, solver_process
from filamentry.planner.models import RunRow
from filamentry.planner.plan_contracts import DraftKind
from filamentry.planner.plan_models import CalculationRow, PlanRow
from filamentry.planner.schemas_calculate import CalculationRequest
from filamentry.planner.schemas_draft import (
    DeadlineChange,
    NeededChange,
    OvernightChange,
    PinChange,
)
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading
from filamentry.spools.stock import mark_stock_changed
from tests.planner_scene import (
    PlannerScene,
    accepted_plan,
    label_prints,
    open_project,
    plate_06_failed,
)
from tests.test_planner_calculate_support import (
    PLANNER,
    add_fit_checks,
    add_model,
    calculate,
    change_draft,
    question_of,
    reservations,
    the_label_ends,
)

pytestmark = pytest.mark.postgres
type Factory = sessionmaker[Session]


@pytest.fixture(autouse=True)
def app(client: TestClient) -> TestClient:
    return client


@pytest.fixture
def first(session: Session, monkeypatch: pytest.MonkeyPatch) -> PlannerScene:
    """Thursday 17:40, without a plan."""
    scene = open_project(session, monkeypatch)
    add_fit_checks(scene)
    session.commit()

    return scene


@pytest.fixture
def evening(session: Session, monkeypatch: pytest.MonkeyPatch) -> PlannerScene:
    """Thursday 18:16, with a plan, while the label prints until 19:01."""
    scene = label_prints(session, monkeypatch)
    add_fit_checks(scene)
    the_label_ends(session)
    session.commit()

    return scene


def proposal_of(client: TestClient, answer: dict[str, Any]) -> dict[str, Any]:
    found = client.get(f"{PLANNER}/proposals/{answer['proposal_id']}")
    assert found.status_code == 200, found.text
    page: dict[str, Any] = found.json()

    return page


def set_rules(session: Session, **values: Any) -> None:
    settings = planner.get_preferences(session)
    planner.save_preferences(session, OWNER, replace(settings, **values), version=settings.version)
    session.commit()


# --- What it says ---------------------------------------------------------------------------------


def test_the_first_plan_is_a_proposal_that_reserves_nothing(
    client: TestClient, session_factory: Factory, first: PlannerScene
) -> None:
    """D5, criteria 1 and 3."""
    answer = calculate(client, session_factory)
    page = proposal_of(client, answer)

    assert (answer["state"], answer["outcome"], answer["is_proven"]) == ("done", "new_plan", True)
    assert (page["layout"], page["title"]) == ("first_plan", "First plan")
    assert page["headline"] == "The last print ends Monday at 09:49"
    assert (page["totals"]["reserved_g"], page["totals"]["visits"]) == ("1209", 7)
    assert (page["can_accept"], page["changed"], page["has_accepted_plan"]) == (True, [], False)
    assert len(page["visits"]) == 7
    assert [step["starts"]["number"] for step in page["visits"][0]["steps"]] == ["01", "02"]
    assert len(page["days"]) == 5
    assert reservations(first.session) == []


def test_the_nut_holder_next_to_the_plan(
    client: TestClient, session_factory: Factory, evening: PlannerScene
) -> None:
    """D5, criterion 4: at least 16 g short, with what helps, and no black spool."""
    evening.add_plates("12")
    assert evening.project_id is not None
    change_draft(
        evening.session,
        NeededChange(
            kind=DraftKind.NEEDED,
            project_id=evening.project_id,
            plate_id=evening.plates["12"],
            is_optional=True,
        ),
    )
    evening.session.commit()
    before = reservations(evening.session)
    answer = calculate(client, session_factory, plate_id=str(evening.plates["12"]))
    page = proposal_of(client, answer)
    kinds = [one["kind"] for one in page["smallest_changes"]]

    assert page["layout"] == "does_not_fit"
    assert page["headline"] == "White is at least 16 g short for Optional nut holder"
    assert not page["can_accept"]
    assert kinds[:3] == ["leave_out", "weigh_again", "add_spool"]
    assert page["smallest_changes"][0]["changes"][0]["run_id"] == str(evening.runs["12"])
    [shortage] = page["shortages"]
    assert (shortage["needed_g"], shortage["available_g"]) == ("600", "584")
    assert (shortage["short_g"], shortage["at_least"]) == ("16", True)
    assert reservations(evening.session) == before


def test_two_small_white_spools_name_the_frame(
    client: TestClient,
    session: Session,
    session_factory: Factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D5, criterion 5."""
    scene = open_project(session, monkeypatch, net_g={"White": ("292", "292")})
    scene.set_clock("2026-01-15 17:50")
    add_fit_checks(scene)
    session.commit()
    page = proposal_of(client, calculate(client, session_factory))
    [frame] = [row for row in page["rows"] if row["left_out"]]

    assert (frame["plate"]["name"], frame["status"]) == ("Frame", "too_little_filament")
    assert (frame["left_out"]["needed_g"], frame["left_out"]["short_g"]) == ("314", "22")
    assert page["totals"]["reserved_g"] == "895"
    assert page["totals"]["last_print_ends_at"].startswith("2026-01-18T14:03")
    assert "partly_planned" in page["notes"]
    assert page["can_accept"]


def test_a_plate_in_another_colour_is_planned_with_its_new_figures(
    client: TestClient, session_factory: Factory, first: PlannerScene
) -> None:
    """D5, boards K27.27 and K27.28, with the requests of the page: figures for white, then the
    spool with the OK for this planned print."""
    plate = f"/api/v1/imports/plates/{first.plates['05']}"
    white = {"material": "PETG", "colour_name": "White"}
    typed = client.post(
        f"{plate}/estimates",
        json={
            "channels": [{"channel": 1, "grams": "20.00", **white}],
            "duration_s": 3600,
            "not_used": [],
            "for_filaments": [white],
        },
    )
    assert typed.status_code < 300, typed.text
    [figures] = [
        one
        for one in client.get(f"{plate}/figures").json()
        if one["summary"]["for_filaments"] == [white]
    ]
    assert figures["verdict"]["state"] == "current"

    about = {"run_id": str(first.runs["05"]), "channel": 1}
    saved = client.patch(
        f"{PLANNER}/draft",
        json={
            "changes": [
                {"kind": "spool", "spool_id": str(first.spools["White"]), **about},
                {
                    "kind": "approval",
                    "is_approved": True,
                    "estimate_id": figures["summary"]["estimate_id"],
                    **about,
                    **white,
                },
            ]
        },
    )
    assert saved.status_code == 200, saved.text

    page = proposal_of(client, calculate(client, session_factory))
    [row] = [one for one in page["rows"] if one["plate"]["number"] == "05"]

    assert row["left_out"] is None
    assert row["lines"][0]["spool"]["label"] == "White"
    # 20 g and the reserve of 8 % and 3 g: never the black figures.
    assert (row["lines"][0]["reserved_g"], row["duration_s"]) == ("25", 3600)


def test_a_missed_deadline_names_the_plate_that_really_helps(
    client: TestClient, session_factory: Factory, first: PlannerScene
) -> None:
    assert first.project_id is not None
    deadline = DeadlineChange(
        kind=DraftKind.DEADLINE,
        project_id=first.project_id,
        deadline_at=at("2026-01-18 23:00"),
        when_late="do_not_plan",
    )
    change_draft(first.session, deadline)
    first.session.commit()
    [broken] = calculate(client, session_factory)["no_plan"]["broken"]

    assert broken["rule"] == "deadline"
    assert broken["leave_out"] is not None

    left_out = client.patch(
        f"{PLANNER}/draft",
        json={
            "changes": [
                {"kind": "left_out", "run_id": broken["leave_out"]["run_id"], "is_left_out": True}
            ]
        },
    )
    assert left_out.status_code == 200, left_out.text
    assert calculate(client, session_factory)["outcome"] == "new_plan"


def test_a_must_rule_on_time_gives_no_plan(
    client: TestClient, session_factory: Factory, first: PlannerScene
) -> None:
    """D5, criterion 6, and with the exception for the Frame."""
    set_rules(first.session, prints_may_run_overnight=False)
    without = calculate(client, session_factory)
    [broken] = without["no_plan"]["broken"]

    assert (without["outcome"], without["proposal_id"]) == ("no_plan", None)
    assert (broken["rule"], broken["plate"]["name"]) == ("no_overnight", "Frame")
    assert (broken["needed_s"], broken["available_s"]) == (74_409, (15 * 60 + 45) * 60)

    assert first.project_id is not None
    change_draft(
        first.session,
        OvernightChange(
            kind=DraftKind.OVERNIGHT,
            project_id=first.project_id,
            plate_id=first.plates["04"],
            overnight="always",
        ),
    )
    first.session.commit()
    totals = proposal_of(client, calculate(client, session_factory))["totals"]

    assert totals["last_print_ends_at"].startswith("2026-01-21T08:49")
    assert totals["visits"] == 10


# --- The same as the accepted plan ----------------------------------------------------------------


def test_the_accepted_plan_comes_out_again(
    client: TestClient,
    session: Session,
    session_factory: Factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D5, criterion 72."""
    scene = accepted_plan(session, monkeypatch)
    add_fit_checks(scene)
    session.commit()
    answer = calculate(client, session_factory)

    assert (answer["outcome"], answer["proposal_id"]) == ("same_as_accepted", None)
    assert not answer["draft_was_saved"]
    assert session.scalar(select(func.count()).select_from(PlanRow)) == 1


def test_a_draft_that_changes_nothing_in_the_plan_is_saved(
    client: TestClient,
    session_factory: Factory,
    evening: PlannerScene,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    saved: list[dict[str, Any]] = []

    def store(_: Session, values: dict[str, Any]) -> dict[str, Any]:
        saved.append(values)

        return {}

    monkeypatch.setattr(draft, "store_in_projects", store)
    assert evening.project_id is not None
    change = OvernightChange(
        kind=DraftKind.OVERNIGHT,
        project_id=evening.project_id,
        plate_id=evening.plates["04"],
        overnight="always",
    )
    change_draft(evening.session, change)
    evening.session.commit()
    answer = calculate(client, session_factory)

    assert (answer["outcome"], answer["draft_was_saved"]) == ("same_as_accepted", True)
    assert [list(one.values()) for one in saved] == [[change.model_dump(mode="json")]]


def test_a_pin_gives_a_plan_to_compare(
    client: TestClient, session_factory: Factory, evening: PlannerScene
) -> None:
    """D5, criteria 8 and 44: the pin is in the draft, so it is in every calculation."""
    change_draft(evening.session, PinChange(kind=DraftKind.PIN, run_id=evening.runs["06"], place=3))
    evening.session.commit()
    page = proposal_of(client, calculate(client, session_factory))
    pinned = next(row for row in page["rows"] if row["plate"]["number"] == "06")

    assert (page["layout"], page["title"]) == (
        "compare",
        "Front hood and grille pinned to place 3",
    )
    # The plan of the scene doesn't know its visits, so nothing is said about them.
    assert page["headline"] == "Off the bed at the same time"
    assert (pinned["place"], pinned["is_pinned"]) == (3, True)
    assert page["totals"]["last_print_ends_at"].startswith("2026-01-19T11:28")
    assert page["why"][0].startswith("Front hood and grille takes the Friday morning slot.")


def test_a_new_project_shows_both(
    client: TestClient, session_factory: Factory, evening: PlannerScene
) -> None:
    """D5, criterion 18: the sleeve is short enough to go first, and the enclosure keeps its end."""
    model_id, plate_id = add_model(evening, "Split Ethernet sleeve", "12.7", 52)
    evening.session.commit()
    added = client.post(
        f"{PLANNER}/items", json={"model_id": str(model_id), "plate_ids": [str(plate_id)]}
    )
    assert added.status_code == 201, added.text
    page = proposal_of(client, calculate(client, session_factory, cause="model_added"))
    [sleeve] = [row for row in page["rows"] if row["plate"]["plate_id"] == str(plate_id)]

    assert (page["layout"], page["title"]) == ("project_added", "Add Split Ethernet sleeve")
    assert sleeve["place"] is not None
    assert sleeve["lines"][0]["spool"]["label"] not in ("Black A", "White")
    assert page["totals"]["last_print_ends_at"].startswith("2026-01-19T08:49")
    assert {one["name"] for one in page["projects"]} == {"NAS enclosure", "Split Ethernet sleeve"}


def test_a_second_try_is_one_print_from_then_on(
    client: TestClient,
    session: Session,
    session_factory: Factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D5, criterion 13: with a black spool that can hold it."""
    scene = plate_06_failed(session, monkeypatch)
    scene.set_clock("2026-01-19 18:00")
    scene.finish("09")
    spools.record_reading(
        session,
        OWNER,
        scene.spools["Black D"],
        NewReading(rough_net_g=Decimal(900), place_at=at("2026-01-19 18:00")),
    )
    session.commit()
    asked = {"cause": "print_failed", "plate_id": str(scene.plates["06"])}
    first = proposal_of(client, calculate(client, session_factory, **asked))
    again = proposal_of(client, calculate(client, session_factory, **asked))
    tries = [
        [row["plate"]["run_id"] for row in page["rows"] if row["plate"]["try_number"] == 2]
        for page in (first, again)
    ]

    assert (first["layout"], first["title"]) == (
        "after_failure",
        "After Front hood and grille failed",
    )
    assert first["totals"]["last_print_ends_at"].startswith("2026-01-20T00:22")
    assert len(tries[0]) == 1
    assert tries[0] == tries[1]
    rows = session.scalars(select(RunRow).where(RunRow.try_number == 2)).all()
    assert [(str(row.id), row.retry_of_id) for row in rows] == [(tries[0][0], scene.runs["06"])]
    # The page of the one that was replaced leads to the newest.
    old = client.get(f"{PLANNER}/proposals/{first['plan_id']}").json()
    assert (old["state"], old["newest_plan_id"]) == ("replaced", again["plan_id"])


# --- Not on an old answer -------------------------------------------------------------------------


def meanwhile(monkeypatch: pytest.MonkeyPatch, happens: Callable[[], None]) -> None:
    """Something happens while the solver works."""

    def solve(*asked: Any, **options: Any) -> Any:
        found = solver_process.solve(*asked, **options)
        happens()

        return found

    monkeypatch.setattr(run, "solve", solve)


def test_a_spool_that_isnt_used_changed_while_it_was_calculated(
    client: TestClient,
    session_factory: Factory,
    first: PlannerScene,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def weighed() -> None:
        with unit_of_work(session_factory) as session:
            mark_stock_changed(session, [first.spools["Orange 1"]])

    meanwhile(monkeypatch, weighed)
    answer = calculate(client, session_factory)

    assert (answer["outcome"], answer["proposal_id"]) == ("input_changed", None)
    assert first.session.scalar(select(func.count()).select_from(PlanRow)) == 0


def test_a_proposal_says_what_changed_since(
    client: TestClient, session_factory: Factory, first: PlannerScene
) -> None:
    answer = calculate(client, session_factory)

    with unit_of_work(session_factory) as session:
        mark_stock_changed(session, [first.spools["Orange 1"]])

    set_rules(first.session, finish_later_s=0)
    page = proposal_of(client, answer)

    assert (page["changed"], page["can_accept"]) == (["weight", "rules"], False)

    first.set_clock("2026-01-15 18:16")
    first.session.commit()
    assert "first_start_passed" in proposal_of(client, answer)["changed"]


# --- Cancelling and replacing ---------------------------------------------------------------------


def nothing_happened(scene: PlannerScene, before: list[tuple[Any, ...]]) -> bool:
    session = scene.session
    accepted = plan_store.accepted_plan(session)

    return (
        accepted is not None
        and accepted.plan_id == scene.plan_id
        and plan_store.open_proposal(session) is None
        and reservations(session) == before
    )


def test_cancelled_before_it_began(
    client: TestClient, session_factory: Factory, evening: PlannerScene
) -> None:
    """D5, criterion 20."""
    before = reservations(evening.session)
    evening.session.commit()
    started = client.post(f"{PLANNER}/calculations", json={}).json()
    cancelled = client.post(f"{PLANNER}/calculations/{started['calculation_id']}/cancel").json()

    assert cancelled["state"] == "cancelled"
    assert not run_next_job(session_factory, build_job_registry(), Lane.PLANNING)
    assert nothing_happened(evening, before)


def test_cancelled_right_before_the_answer_is_stored(
    client: TestClient,
    session_factory: Factory,
    evening: PlannerScene,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = reservations(evening.session)
    evening.session.commit()

    def cancel() -> None:
        with unit_of_work(session_factory) as session:
            [busy] = session.scalars(select(CalculationRow)).all()
            requests.cancel_calculation(session, busy.id)

    # A pin, so that there would be something to propose.
    change_draft(evening.session, PinChange(kind=DraftKind.PIN, run_id=evening.runs["06"], place=3))
    evening.session.commit()
    meanwhile(monkeypatch, cancel)
    answer = calculate(client, session_factory)

    assert (answer["state"], answer["outcome"]) == ("cancelled", None)
    assert nothing_happened(evening, before)


def test_the_solver_stops_when_nobody_wants_it_any_more(
    client: TestClient, session_factory: Factory, first: PlannerScene
) -> None:
    """The process ends with whatever ``while_waiting`` raises."""

    looks = 0

    def cancelled() -> None:
        nonlocal looks
        looks += 1
        raise JobCancelled

    with pytest.raises(JobCancelled):
        solver_process.solve(
            [question_of(first.session).problem] * 20, limit_s=60, while_waiting=cancelled
        )

    assert looks == 1


def test_without_an_answer_in_time_there_is_none(first: PlannerScene) -> None:

    problems = [question_of(first.session).problem] * 50

    assert solver_process.solve(problems, limit_s=0.5, grace_s=0) is None


def test_two_devices_ask_at_the_same_moment(
    client: TestClient, session_factory: Factory, first: PlannerScene
) -> None:
    def ask() -> str:
        with unit_of_work(session_factory) as session:
            return str(requests.start_calculation(session, CalculationRequest()).calculation_id)

    with ThreadPoolExecutor(4) as pool:
        started = [pool.submit(ask) for _ in range(4)]
        ids = [one.result() for one in started]

    views = [client.get(f"{PLANNER}/calculations/{one}").json() for one in ids]
    states = sorted(one["state"] for one in views)

    assert states == ["replaced", "replaced", "replaced", "waiting"]
    [waiting] = [one["calculation_id"] for one in views if one["state"] == "waiting"]
    assert {one["replaced_by"] for one in views if one["state"] == "replaced"} == {waiting}


def test_looking_longer_asks_the_same_again(client: TestClient, first: PlannerScene) -> None:
    started = client.post(f"{PLANNER}/calculations", json={"cause": "rules"}).json()
    longer = client.post(f"{PLANNER}/calculations/{started['calculation_id']}/longer").json()

    assert (started["limit_s"], longer["limit_s"]) == (60, 300)
    first.session.expire_all()
    row = first.session.get_one(CalculationRow, longer["calculation_id"])
    assert row.request["cause"] == "rules"


# --- Nothing to calculate -------------------------------------------------------------------------


def test_the_end_of_a_running_print_is_asked_first(
    client: TestClient,
    session: Session,
    session_factory: Factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    label_prints(session, monkeypatch)
    session.commit()

    assert calculate(client, session_factory)["outcome"] == "end_unknown"


def test_without_hours_or_plates_nothing_is_calculated(
    client: TestClient, session_factory: Factory, session: Session
) -> None:
    assert calculate(client, session_factory)["outcome"] == "no_hours"
