""" "Mark as started" with spools in other slots than the numbers of their colours in the file.

Slots 1 to 4 hold Black A, Black B, Black C and White. Every plate has one colour, which is number 1
in its file, so nothing may go by slot 1. Nothing here starts a print.
"""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER
from filamentry.demo.data import at
from filamentry.planner import marks
from filamentry.planner.follow import print_log
from filamentry.planner.follow.facts import PlanNow, read_plan_now
from filamentry.planner.follow.filament import PlanFilament
from filamentry.planner.follow.forecast import forecast_of
from filamentry.planner.follow.names import Names
from filamentry.planner.follow.rows import PlanRows
from filamentry.planner.schemas_follow import StartSpool
from filamentry.printer import service as printer
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotChange, SlotKind
from tests.planner_scene import PlannerScene, accepted_plan, grams_of

pytestmark = pytest.mark.postgres

ATTEMPTS = "/api/v1/printer/attempts"
SLOTS = "/api/v1/filament/slots"
LOADED = ("Black A", "Black B", "Black C", "White")
LOADED_AT = "2026-01-16 07:00"
STARTED_AT = "2026-01-16 07:15"


@pytest.fixture
def scene(session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> PlannerScene:
    """Friday morning: 01 and 02 are printed, and Lower panel is next."""
    made = accepted_plan(session, monkeypatch)
    made.set_clock("2026-01-16 07:20")
    made.finish("01")
    made.finish("02")

    for slot, spool in enumerate(LOADED, start=1):
        change = SlotChange(
            made.printer.id,
            SlotKind.FEEDER,
            slot,
            made.spools[spool],
            at(LOADED_AT),
            move=True,
        )
        spools.assign_slot(session, OWNER, change, demo_at=at("2026-01-16 07:20"))

    session.commit()

    return made


def mark(scene: PlannerScene, number: str, spool: str) -> tuple[UUID, UUID]:
    marked = marks.mark_started(
        scene.session,
        OWNER,
        scene.runs[number],
        started_at=at(STARTED_AT),
        spools=[StartSpool(channel=1, spool_id=scene.spools[spool])],
    )
    scene.session.commit()

    return marked.attempt_id, marked.event_id


@pytest.mark.parametrize(("number", "spool"), [("10", "Black C"), ("04", "White")])
def test_the_history_names_the_chosen_spool(scene: PlannerScene, number: str, spool: str) -> None:
    _, event_id = mark(scene, number, spool)

    entry = activity.get_event(scene.session, event_id)
    named = [item.name for item in entry.items if item.kind == "spool"]

    assert f"on {spool} " in entry.summary
    assert named == [spool]


@pytest.mark.parametrize(("spool", "slot"), [("Black C", 3), ("Black D", None)])
def test_the_started_row_does_not_show_the_planned_slot(
    scene: PlannerScene, client: TestClient, spool: str, slot: int | None
) -> None:
    mark(scene, "10", spool)

    response = client.get("/api/v1/planner/plates", params={"q": "10"})
    assert response.status_code == 200
    [row] = [
        item
        for item in response.json()["items"]
        if item["plate"]["run_id"] == str(scene.runs["10"])
    ]
    assert row["has_started"]
    assert row["lines"][0]["slot"] == slot


def test_the_running_print_holds_the_chosen_spool_and_no_other(scene: PlannerScene) -> None:
    before = scene.amounts("Black A")
    attempt_id, _ = mark(scene, "10", "Black C")

    [running] = [
        one for one in printer.unsettled_prints(scene.session) if one.attempt_id == attempt_id
    ]
    [filament] = running.filaments

    assert [one.spool_id for one in filament.spools] == [scene.spools["Black C"]]
    assert filament.channel != 1
    assert scene.amounts("Black A") == before


def test_a_hand_logged_row_shows_the_slots_of_both_spools(scene: PlannerScene) -> None:
    run_id = scene.runs["10"]
    black, white = scene.spools["Black C"], scene.spools["White"]
    print_log.write_start(
        scene.session,
        OWNER,
        plate_id=scene.plates["10"],
        run_id=run_id,
        started_at=at(STARTED_AT),
        spools={1: black, 2: white},
    )
    current = read_plan_now(scene.session)
    assert current is not None
    run = next(one for one in current.plan.runs if one.run_id == run_id)
    [line] = run.lines
    two_colours = replace(run, lines=(line, replace(line, channel=2, spool_id=white, slot=2)))
    runs = tuple(two_colours if one.run_id == run_id else one for one in current.plan.runs)
    now = PlanNow(scene.session, replace(current.plan, runs=runs))
    rows = PlanRows(now, forecast_of(now), Names(now), PlanFilament(now))

    assert [line.slot for line in rows.by_run[run_id].lines] == [3, 4]


def change_slot(
    client: TestClient, scene: PlannerScene, slot: int, spool: str
) -> dict[str, object]:
    """It turns out that this spool was in the slot all along."""
    body = {
        "printer_id": str(scene.printer.id),
        "slot_kind": "feeder",
        "channel": slot,
        "content": "spool",
        "spool_id": str(scene.spools[spool]),
        "since": (at(STARTED_AT) - timedelta(minutes=5)).isoformat(),
        "move": True,
    }
    response = client.put(SLOTS, json=body, headers={"Idempotency-Key": str(uuid4())})
    assert response.status_code == 200, response.text
    found: dict[str, object] = response.json()

    return found


def finish_as_the_form_says(client: TestClient, attempt_id: UUID) -> None:
    form = client.get(f"{ATTEMPTS}/{attempt_id}/form").json()
    [line] = form["lines"]
    saved = client.post(
        f"{ATTEMPTS}/{attempt_id}/confirm",
        json={
            "version": form["version"],
            "basis": form["basis"],
            "result": "good",
            "lines": [
                {
                    "spool_id": line["spool"]["spool_id"],
                    "channel": line["channel"],
                    "grams": "147",
                }
            ],
        },
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert saved.status_code == 200, saved.text


def test_the_started_row_keeps_its_slot_after_confirmation(
    scene: PlannerScene, client: TestClient
) -> None:
    attempt_id, _ = mark(scene, "10", "Black C")
    scene.set_clock("2026-01-16 21:00")
    scene.session.commit()
    finish_as_the_form_says(client, attempt_id)

    response = client.get("/api/v1/planner/plates", params={"q": "10"})
    assert response.status_code == 200
    [row] = [
        item
        for item in response.json()["items"]
        if item["plate"]["run_id"] == str(scene.runs["10"])
    ]
    assert row["status"] == "finished"
    assert row["lines"][0]["slot"] == 3


@pytest.mark.parametrize(("grams", "slot"), [("0", None), (None, 3)])
def test_only_spools_that_may_have_been_used_keep_their_slot_after_confirmation(
    scene: PlannerScene, client: TestClient, grams: str | None, slot: int | None
) -> None:
    attempt_id, _ = mark(scene, "10", "Black C")
    scene.set_clock("2026-01-16 21:00")
    scene.session.commit()
    form = client.get(f"{ATTEMPTS}/{attempt_id}/form").json()
    saved = client.post(
        f"{ATTEMPTS}/{attempt_id}/confirm",
        json={
            "version": form["version"],
            "basis": form["basis"],
            "result": "good",
            "lines": [
                {"spool_id": str(scene.spools["Black C"]), "channel": 3, "grams": grams},
                {"spool_id": str(scene.spools["Black B"]), "grams": "147"},
            ],
        },
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert saved.status_code == 200, saved.text
    [original] = [
        line
        for line in saved.json()["usage_lines"]
        if line["spool_id"] == str(scene.spools["Black C"])
    ]
    assert (None if original["grams"] is None else Decimal(original["grams"])) == (
        None if grams is None else Decimal(grams)
    )

    response = client.get("/api/v1/planner/plates", params={"q": "10"})
    assert response.status_code == 200
    [row] = [
        item
        for item in response.json()["items"]
        if item["plate"]["run_id"] == str(scene.runs["10"])
    ]
    assert row["lines"][0]["slot"] == slot


@pytest.mark.parametrize(
    ("slot", "is_asked"), [(3, True), (1, False)], ids=["its own slot", "the number in the file"]
)
def test_a_late_swap_is_about_the_slot_the_spool_was_in(
    scene: PlannerScene, client: TestClient, slot: int, is_asked: bool
) -> None:
    attempt_id, _ = mark(scene, "10", "Black C")
    scene.set_clock("2026-01-16 21:00")
    scene.session.commit()
    finish_as_the_form_says(client, attempt_id)

    asked = change_slot(client, scene, slot, "Black D")
    prints = asked["confirmed_prints"]
    assert isinstance(prints, list)

    assert [one["attempt_id"] for one in prints] == ([str(attempt_id)] if is_asked else [])

    if is_asked:
        assert Decimal(prints[0]["grams"]) == 147
        assert prints[0]["from_spool"]["id"] == str(scene.spools["Black C"])


def test_the_log_of_a_planned_print_opens_with_the_spool_of_the_plan(
    scene: PlannerScene, client: TestClient
) -> None:
    """Three black spools are loaded, so only the plan says which one it is."""

    def filled_in() -> tuple[str | None, int | None, str | None]:
        asked = {
            "result": "good",
            "plate_id": str(scene.plates["10"]),
            "planned_run_id": str(scene.runs["10"]),
        }
        [line] = client.post(f"{ATTEMPTS}/draft-form", json=asked).json()["lines"]

        return line["spool"] and line["spool"]["label"], line["channel"], line["suggested_g"]

    assert filled_in() == ("Black C", 3, str(grams_of("10")))

    # Marked, and taken back again.
    _, event_id = mark(scene, "10", "Black C")
    marks.undo_mark(scene.session, OWNER, event_id)
    scene.session.commit()

    assert filled_in() == ("Black C", 3, str(grams_of("10")))
