"""The phone scenes across HTTP, the committed queue, the library and the stock ledger."""

from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.planner.follow.round import keep_retries
from filamentry.planner.models import ProjectPlateRow, RunRow
from filamentry.planner.plan_models import PlateLinkRow
from filamentry.planner.problem.build import ask, planner_now
from filamentry.planner.shelf import Shelf
from filamentry.printer.models import Attempt
from filamentry.spools.free_filament_types import HeldAs
from filamentry.spools.models import WeighIn
from tests.filament_scene import at, empty_scene, follow
from tests.test_printer_results_support import ATTEMPTS, Workshop, key
from tests.test_spools_support import hold, reserve

pytestmark = pytest.mark.postgres
QUEUE = "/api/v1/planner/queue"


@pytest.fixture
def phone(
    client: TestClient, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> Workshop:
    with session_factory.begin() as session:
        scene = empty_scene(session)
        scene.add("Black A", 100)
        scene.load(1, "Black A")
        desk = Workshop(client, session_factory, scene.printer.id, scene.spools, scene.runs)
    follow(monkeypatch)
    return desk


def clip(phone: Workshop) -> UUID:
    phone.model("Clip")
    return phone.plate("Clip", "01", "24", copies=4, duration_s=1200)


def queue(phone: Workshop, name: str = "Clip") -> dict[str, Any]:
    saved = phone.client.post(QUEUE, headers=key(), json={"model_id": str(phone.models[name])})
    assert saved.status_code == 200, saved.text
    item: dict[str, Any] = saved.json()
    return item


def balance(phone: Workshop) -> tuple[Decimal | None, Decimal, Decimal | None]:
    free = phone.free("Black A")
    return free.net_g, free.reserved_g, free.free_g


def test_scene_2_start_done_one_print_four_pieces(phone: Workshop) -> None:
    plate = clip(phone)
    [run] = queue(phone)["run_ids"]
    with phone.factory.begin() as session:
        reserve(session, hold(phone.spools["Black A"], UUID(run), 29, 24))
    path = f"/api/v1/planner/runs/{run}/record"
    draft = phone.client.post(
        f"{ATTEMPTS}/draft-form", json={"planned_run_id": run, "status": "started"}
    )
    assert draft.status_code == 200, draft.text
    form = draft.json()
    assert [row["copies"] for row in form["parts"]] == [4]
    assert Decimal(form["lines"][0]["estimate_g"]) == 24
    start = phone.client.post(
        path,
        headers=key(),
        json={
            "action": "started",
            "plate_id": str(plate),
            "planned_run_id": run,
            "basis": form["basis"],
            "lines": [phone.line("Black A", None)],
        },
    )
    assert start.status_code == 200, start.text
    assert balance(phone) == tuple(map(Decimal, (100, 29, 71)))
    assert phone.good_pieces("Clip") == 0
    done = phone.client.post(
        path,
        headers=key(),
        json={
            "action": "good",
            "attempt_id": start.json()["id"],
            "version": start.json()["version"],
        },
    )
    assert done.status_code == 200, done.text
    assert len({r.json()["id"] for r in (start, done)}) == 1
    assert balance(phone) == tuple(map(Decimal, (76, 0, 76)))
    assert phone.good_pieces("Clip") == 4
    with phone.factory() as session:
        assert session.scalar(select(func.count()).select_from(Attempt)) == 1


def test_scene_3_lost_confirmation_correct_undo(phone: Workshop) -> None:
    printed = phone.observed("Clip", 1, started="18:00", ended="19:00", plate_id=clip(phone))
    with phone.factory.begin() as session:
        attempt = session.get_one(Attempt, printed)
        attempt.start_estimates = [
            {**row, "provenance": "slicer"} for row in attempt.start_estimates or []
        ]
    path = f"{ATTEMPTS}/{printed}/confirm"
    body = {"result": "good", "version": phone.get(printed)["version"], "patch": True}
    retry = key()
    assert phone.net("Black A") == 100
    replies = [phone.client.post(path, json=body, headers=retry) for _ in range(2)]
    assert [r.status_code for r in replies] == [200, 200]
    assert [r.json()["settlement_number"] for r in replies] == [1, 1]
    assert phone.net("Black A") == 76 and phone.good_pieces("Clip") == 4
    [line] = replies[0].json()["usage_lines"]
    assert line["provenance"] == "slicer"
    corrected = phone.send(
        printed,
        "confirm",
        patch=True,
        corrects=1,
        lines=[{"line_id": line["line_id"], "grams": "18"}],
    )
    assert corrected.is_success, corrected.text
    assert phone.net("Black A") == 82 and phone.good_pieces("Clip") == 4
    assert phone.undo(corrected.json()["undo_id"]).is_success
    assert phone.net("Black A") == 76 and phone.good_pieces("Clip") == 4
    assert phone.get(printed)["usage_lines"] == [line]


def test_scene_4_failed_and_replayed_once(phone: Workshop) -> None:
    clip(phone)
    [run] = queue(phone)["run_ids"]
    path = f"/api/v1/planner/runs/{run}/record"
    body = {"action": "failed", "lines": [phone.line("Black A", None)]}
    retry = key()
    replies = [phone.client.post(path, json=body, headers=retry) for _ in range(2)]
    assert [r.status_code for r in replies] == [200, 200]
    assert len({r.json()["id"] for r in replies}) == 1
    failed = replies[0].json()
    assert failed["owner_result"] == "failed" and failed["usage_lines"][0]["grams"] is None
    assert phone.good_pieces("Clip") == 0
    with phone.factory.begin() as session:
        keep_retries(session)
        keep_retries(session)
        [replacement] = session.scalars(select(RunRow).where(RunRow.retry_of_id == UUID(run)))
        assert (replacement.copy_number, replacement.try_number) == (1, 2)
        assert session.scalar(select(func.count()).select_from(Attempt)) == 1
    assert phone.free("Black A").new_plates_g == 0
    assert phone.undo(failed["undo_id"]).is_success
    assert phone.client.get(QUEUE).json()[0]["run_ids"] == [run]
    assert [row["run_id"] for row in phone.client.get(QUEUE + "/forecast").json()["rows"]] == [run]


def test_scene_5_independent_print_keeps_the_queued_copy(phone: Workshop) -> None:
    plate = clip(phone)
    [original] = queue(phone)["run_ids"]
    started = phone.log(
        None,
        status="started",
        model_id=str(phone.models["Clip"]),
        plate_id=str(plate),
        outside_plan=True,
    )
    assert started["planned_run_id"] is None
    with phone.factory() as session:
        now = planner_now(session)
        bed = ask(session, now).bed
        [running] = bed.running
        assert running.attempt_id == UUID(started["id"]) and running.planned_run_id is None
        assert running.ends_at is not None and bed.free_from(now) == running.ends_at > now
    failed = phone.confirm(started["id"], "failed", patch=True, lines=[])
    assert failed["outside_plan"] and failed["planned_run_id"] is None
    with phone.factory.begin() as session:
        keep_retries(session)
        assert list(session.scalars(select(RunRow.id))) == [UUID(original)]
    assert phone.good_pieces("Clip") == 0
    assert phone.client.get(QUEUE).json()[0]["run_ids"] == [original]


def test_scene_6_twelve_plates_and_four_reasons_to_wait(phone: Workshop) -> None:
    phone.weigh("Black A", 232, "09:00")
    parts = [f"Part {n}" for n in range(12)]
    phone.model("Enclosure", *parts)
    plates = [
        phone.plate(
            "Enclosure",
            str(i + 1),
            None if i in (9, 10) else "24",
            part,
            duration_s=None if i in (9, 10) else 1200,
        )
        for i, part in enumerate(parts)
    ]
    item = queue(phone, "Enclosure")
    assert len(set(item["run_ids"])) == 12 and not item["missing_part_ids"]
    # Fit links belong to the project. Set the physical dependency before reading the forecast.
    with phone.factory.begin() as session:
        rows = {r.plate_id: r.id for r in session.scalars(select(ProjectPlateRow))}
        for kind in ("order", "fit"):
            session.add(
                PlateLinkRow(before_id=rows[plates[0]], after_id=rows[plates[11]], kind=kind)
            )
    forecast = phone.client.get(f"{QUEUE}/forecast").json()
    assert (forecast["ready"], forecast["waiting"]) == (8, 4)
    assert len(forecast["rows"]) == 12
    assert {row["run_id"] for row in forecast["rows"]} == set(item["run_ids"])
    assert all(row["reserved_g"] is None for row in forecast["rows"])
    reasons = [why.lower() for row in forecast["rows"] for why in row["reasons"]]
    assert sum("fit" in why for why in reasons) == 1
    assert sum("filament" in why for why in reasons) == 1
    assert sum("slice" in why or "time" in why for why in reasons) == 2
    assert balance(phone) == tuple(map(Decimal, (232, 0, 232)))
    assert queue(phone, "Enclosure")["item_id"] == item["item_id"]
    assert len(phone.client.get(QUEUE).json()) == 1


def test_scene_7_one_anchor_no_confirmation(phone: Workshop) -> None:
    spool = phone.spools["Black A"]
    phone.weigh("Black A", 500, "17:00")
    printed = phone.observed("Clip", 1, started="18:00", ended="19:00", plate_id=clip(phone))
    readings = select(func.count()).select_from(WeighIn).where(WeighIn.spool_id == spool)
    with phone.factory() as session:
        before = session.scalar(readings)
        assert before is not None
    path = f"/api/v1/filament/spools/{spool}/weigh-ins"
    saved = phone.client.post(path, headers=key(), json={"weight_only": True, "gross_g": "600"})
    assert saved.is_success, saved.text
    assert phone.net("Black A") == 400
    assert phone.get(printed)["owner_result"] is None and phone.good_pieces("Clip") == 0
    with phone.factory() as session:
        assert session.scalar(readings) == before + 1


def test_separate_use_of_a_weight_remains_in_prints_to_confirm_until_answered(
    phone: Workshop,
) -> None:
    printed = phone.observed("Clip", 1, started="18:00", ended="19:00")
    spool = phone.spools["Black A"]
    path = f"/api/v1/filament/spools/{spool}/weigh-ins"
    saved = phone.client.post(path, headers=key(), json={"weight_only": True, "gross_g": "277"})
    assert saved.status_code == 201, saved.text
    reading = saved.json()
    offer = reading["measures"]
    assert Decimal(offer["used_g"]) == 23 and offer["attempt_id"] == str(printed)
    body = {field: offer[field] for field in ("attempt_id", "version", "basis")}
    url = f"/api/v1/filament/weigh-ins/{reading['weigh_in_id']}/apply"
    token = key()
    applied = phone.client.post(url, headers=token, json=body)
    assert applied.status_code == 200, applied.text
    assert phone.client.post(url, headers=token, json=body).json() == applied.json()
    assert phone.net("Black A") == 77
    waiting = phone.waiting()
    assert not waiting["with_estimate"]
    [row] = waiting["needs_number"]
    assert row["attempt"]["id"] == str(printed)
    assert row["attempt"]["owner_result"] is None and row["attempt"]["usage_confirmed"]
    event = applied.json()["event_id"]
    assert phone.client.post(f"/api/v1/filament/undo/{event}", json={}, headers=key()).is_success
    assert not phone.get(printed)["usage_confirmed"] and phone.net("Black A") == 77


def test_scene_8_one_blank_spool_and_no_automatic_match(phone: Workshop) -> None:
    request = key()
    replies = [phone.client.post("/api/v1/spools", json={}, headers=request) for _ in range(2)]
    assert [r.status_code for r in replies] == [201, 201]
    first, again = [r.json() for r in replies]
    assert first == again and first["code"]
    assert all(
        first[field] is None
        for field in ("material", "colour_name", "colour_hex", "bought_net_g", "net_g")
    )
    with phone.factory() as session:
        shelf = Shelf(session).on_hand(for_sample=False, loaded_only=False)
        assert [s.ref.spool_id for s in shelf.spools] == [phone.spools["Black A"]]


def test_edit_one_colour_and_duration_without_replacing_the_other_colour(phone: Workshop) -> None:
    phone.model("Label")
    plate = phone.two_colour_plate("Label", "01")
    path = f"/api/v1/imports/plates/{plate}/estimates"
    body = {"patch": True, "duration_s": 1234, "channels": [{"channel": 2, "grams": "6.123"}]}
    request = key()
    response = phone.client.post(path, headers=request, json=body)
    assert response.status_code == 201, response.text
    saved = response.json()
    assert saved["duration_s"] == 1234
    assert [
        (row["channel"], row["colour_name"], row["material"], Decimal(row["grams"]))
        for row in saved["channels"]
    ] == [(1, "Black", "PETG", Decimal("2.1")), (2, "White", "PETG", Decimal("6.123"))]
    assert phone.client.post(path, headers=request, json=body).json() == saved


def test_chosen_spool_beats_a_loaded_reservation(phone: Workshop) -> None:
    from tests.test_spools_support import add_spool

    clip(phone)
    [run] = queue(phone)["run_ids"]
    with phone.factory.begin() as session:
        other = add_spool(session, "Black B", 100)
        reserve(session, hold(phone.spools["Black A"], UUID(run), 29, 24))
        session.get_one(RunRow, UUID(run)).chosen_spools = [
            {"channel": 1, "spool_id": str(other), "approved": None}
        ]
    form = phone.client.post(
        f"{ATTEMPTS}/draft-form", json={"planned_run_id": run, "status": "started"}
    ).json()
    assert [line["spool"]["spool_id"] for line in form["lines"]] == [str(other)]
    done = phone.client.post(
        f"/api/v1/planner/runs/{run}/record",
        headers=key(),
        json={"action": "good", "lines": [{"spool_id": str(other), "channel": 1, "grams": "24"}]},
    )
    assert done.is_success, done.text
    assert balance(phone) == tuple(map(Decimal, (100, 0, 100)))


def test_open_manual_print_can_be_named_and_found_again(phone: Workshop) -> None:
    clip(phone)
    start = phone.log(None, status="started", model_id=str(phone.models["Clip"]), outside_plan=True)
    other = phone.log(None, status="started", name="Other", outside_plan=True)
    active = phone.client.get("/api/v1/printer/page").json()["active_manual"]
    assert {row["id"] for row in active} == {start["id"], other["id"]}
    renamed = phone.send(start["id"], "confirm", name="Blue clip", patch=True)
    assert renamed.is_success, renamed.text
    assert renamed.json()["label"] == "Blue clip" and renamed.json()["owner_result"] is None
    assert phone.undo(renamed.json()["undo_id"]).is_success
    assert phone.get(start["id"])["label"] == start["label"]


def test_subset_of_two_plates_stays_distinct_from_the_whole_model(phone: Workshop) -> None:
    first = clip(phone)
    second = phone.plate("Clip", "02", "10")
    phone.plate("Clip", "03", "15")
    body = {"model_id": str(phone.models["Clip"]), "plate_ids": [str(first), str(second)]}
    result = phone.client.post(QUEUE, json=body, headers=key())
    assert result.is_success, result.text
    assert len(result.json()["run_ids"]) == 2
    assert {row["plate_id"] for row in phone.client.get(QUEUE + "/forecast").json()["rows"]} == {
        str(first),
        str(second),
    }
    assert (
        phone.client.post(QUEUE, json=body, headers=key()).json()["item_id"]
        == result.json()["item_id"]
    )
    assert (
        phone.client.post(
            QUEUE, json={**body, "plate_ids": [str(first), str(first)]}, headers=key()
        ).status_code
        == 422
    )


@pytest.mark.parametrize("timed", [True, False])
@pytest.mark.parametrize("persisted", [False, True])
def test_removing_retry_keeps_failed_print_and_its_stock(
    phone: Workshop, persisted: bool, timed: bool
) -> None:
    clip(phone)
    item = queue(phone)
    [run] = item["run_ids"]
    # Quick rule 5, "nothing is booked twice", and the approved plan, "Debit only known
    # use after the anchor." An untimed failure must instead hold exactly those 6 g.
    body = {"action": "failed", "lines": [phone.line("Black A", "6")]}
    if timed:
        body.update(started_at=at("18:01").isoformat(), ended_at=at("18:40").isoformat())
    failed = phone.client.post(
        f"/api/v1/planner/runs/{run}/record",
        headers=key(),
        json=body,
    )
    assert failed.is_success, failed.text
    before = phone.free("Black A")
    assert before.new_plates_g == 94
    if persisted:
        with phone.factory.begin() as session:
            keep_retries(session)
    forecast = phone.client.get(QUEUE + "/forecast").json()
    [retry] = forecast["rows"]
    assert retry["retry_for"] == failed.json()["id"]
    saved = phone.client.patch(
        f"{QUEUE}/{item['item_id']}",
        headers=key(),
        json={
            "operation": "remove_retry",
            "version": forecast["items"][0]["version"],
            "failed_print_id": failed.json()["id"],
        },
    )
    assert saved.is_success, saved.text
    with phone.factory.begin() as session:
        keep_retries(session)
    [row] = phone.client.get(QUEUE + "/forecast").json()["rows"]
    assert (row["run_id"], row["state"]) == (run, "stopped")
    assert phone.free("Black A") == before
    if timed:
        assert phone.net("Black A") == 94
    else:
        assert before.net_g == 100 and before.is_upper_bound and before.free_g is None
        [held] = before.holds
        assert held.held_as is HeldAs.UNSPLIT_TOTAL and held.grams == 6 and held.counts
        assert held.print_id == UUID(failed.json()["id"])
    assert phone.get(failed.json()["id"])["owner_result"] == "failed"
    undo = phone.client.post("/api/v1/planner/undo/" + saved.json()["event_id"], headers=key())
    assert undo.is_success, undo.text
    assert (
        phone.client.get(QUEUE + "/forecast").json()["rows"][0]["retry_for"] == failed.json()["id"]
    )


def test_started_without_a_reservation_still_shows_its_estimate(phone: Workshop) -> None:
    clip(phone)
    [run] = queue(phone)["run_ids"]
    start = phone.client.post(
        f"/api/v1/planner/runs/{run}/record", headers=key(), json={"action": "started"}
    )
    assert start.is_success, start.text
    [row] = phone.client.get(QUEUE + "/forecast").json()["rows"]
    assert row["state"] == "running" and row["duration_s"] == 1200
    assert Decimal(row["estimate_g"]) == 24
    assert row["reserved_g"] is None
