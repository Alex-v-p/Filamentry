"""30 December decisions, across the print, filament and history APIs."""

from decimal import Decimal

import pytest

from tests.test_printer_results_support import ATTEMPTS, Workshop, workshop
from tests.test_quick_scenes import balance, clip, phone

__all__ = ["phone", "workshop"]
pytestmark = pytest.mark.postgres


def test_count_now_without_inventing_a_print_time(phone: Workshop) -> None:
    saved = phone.log(lines=[phone.line("Black A", "12.7")])
    assert balance(phone) == (Decimal("87.3"), Decimal(0), Decimal("87.3"))
    assert saved["started_at"] is None
    changed = phone.confirm(saved["id"], "failed", patch=True)
    assert Decimal(changed["usage_lines"][0]["grams"]) == Decimal("12.7")
    assert phone.net("Black A") == Decimal("87.3")


def test_choose_after_a_log_without_a_spool(phone: Workshop) -> None:
    saved = phone.log(lines=[phone.line(None, "12.7", channel=None)])
    assert balance(phone) == tuple(map(Decimal, (100, 0, 100)))
    assert not phone.free("Black A").holds

    def missing() -> list[str]:
        return list(phone.client.get("/api/v1/filament").json()["unassigned_print_ids"])

    assert missing() == [saved["id"]]
    [line] = phone.form(saved["id"])["saved"]["lines"]
    phone.confirm(
        saved["id"],
        patch=True,
        lines=[{"line_id": line["line_id"], "spool_id": str(phone.spools["Black A"])}],
    )
    assert balance(phone) == (Decimal("87.3"), Decimal(0), Decimal("87.3"))
    assert missing() == []


def test_plate_offers_loaded_spool_and_time_of_last_weighing(phone: Workshop) -> None:
    plate = clip(phone)
    draft = phone.client.post(
        ATTEMPTS + "/draft-form", json={"plate_id": str(plate), "result": "good"}
    )
    assert draft.is_success, draft.text
    [line] = draft.json()["lines"]
    assert line["spool"]["spool_id"] == str(phone.spools["Black A"])
    assert Decimal(line["estimate_g"]) == 24
    assert line["question"]["counted_after"]
    saved = phone.log(
        plate_id=str(plate), lines=[phone.line("Black A", "24", provenance="predicted")]
    )
    assert saved["usage_lines"]
    assert balance(phone) == tuple(map(Decimal, (76, 0, 76)))


def test_activity_offers_the_current_print_undo(phone: Workshop) -> None:
    def offered(event: str) -> str | None:
        row = phone.client.get("/api/v1/activity/" + event).json()
        value = row["event"]["facts"].get("print_undo_id")
        return str(value) if value else None

    logged = phone.log(lines=[phone.line("Black A", "12.7")])
    assert offered(logged["event_id"]) == logged["undo_id"]
    corrected = phone.confirm(logged["id"], patch=True, lines=[phone.line("Black A", "18")])
    assert offered(logged["event_id"]) is None
    assert offered(corrected["event_id"]) == corrected["undo_id"]
    assert phone.net("Black A") == 82
    assert phone.undo(corrected["undo_id"]).is_success
    assert phone.net("Black A") == Decimal("87.3")
    assert offered(corrected["event_id"]) is None


def test_latest_result_per_part(phone: Workshop) -> None:
    from filamentry.library.page import model_page

    model = phone.model("Car", "Front hood", "Grille")
    plate = phone.plate("Car", "01", "24", "Front hood", "Grille")

    def results() -> list[str | None]:
        with phone.factory() as session:
            block = model_page(session, model).parts
            assert block
            return [getattr(row, "last_result", None) for row in block.parts]

    phone.log("failed", plate_id=str(plate), started_at="09:00", ended_at="10:00")
    assert results() == ["failed", "failed"]
    good = phone.log(plate_id=str(plate), started_at="11:00", ended_at="12:00")
    assert results() == ["good", "good"]
    assert phone.undo(good["undo_id"]).is_success
    assert results() == ["failed", "failed"]


def test_only_fitting_spool_when_slot_empty(phone: Workshop) -> None:
    plate = clip(phone)
    phone.swap(1, None, "12:00")
    response = phone.client.post(
        ATTEMPTS + "/draft-form", json={"plate_id": str(plate), "result": "good"}
    )
    assert response.is_success, response.text
    [line] = response.json()["lines"]
    assert line["spool"]["spool_id"] == str(phone.spools["Black A"])
    assert Decimal(line["estimate_g"]) == 24


def test_blank_after_weighing_keeps_the_whole_amount(phone: Workshop) -> None:
    phone.weigh("Black A", 90, "12:00")
    logged = phone.log(
        started_at="11:20",
        ended_at="12:30",
        lines=[phone.line("Black A", "12.7", part_after_unknown=True)],
    )
    [line] = logged["usage_lines"]
    changed = phone.confirm(
        logged["id"],
        patch=True,
        lines=[{"line_id": line["line_id"], "part_after_unknown": True, "after_weigh_in_g": None}],
    )
    [usage] = changed["usage_lines"]
    assert Decimal(usage["grams"]) == Decimal("12.7")
    assert usage["part_after_unknown"]
    assert phone.free("Black A").is_upper_bound


def test_prefers_loaded_then_previous_spool_for_model(workshop: Workshop) -> None:
    workshop.model("Sleeve")
    plate = workshop.plate("Sleeve", "One", "12.7")
    workshop.log(plate_id=str(plate), lines=[workshop.line("Black C", "12.7", channel=None)])

    def suggestion() -> str:
        result = workshop.client.post(
            ATTEMPTS + "/draft-form", json={"plate_id": str(plate), "result": "good"}
        )
        assert result.is_success, result.text
        [line] = result.json()["lines"]
        assert Decimal(line["estimate_g"]) == Decimal("12.7")
        return str(line["spool"]["spool_id"])

    assert suggestion() == str(workshop.spools["Black A"])
    workshop.swap(1, None, "19:00")
    assert suggestion() == str(workshop.spools["Black C"])


def test_start_keeps_displayed_spool_even_if_plan_changes(phone: Workshop) -> None:
    from uuid import UUID

    from filamentry.planner.models import RunRow
    from tests.test_quick_scenes import queue
    from tests.test_spools_support import add_spool

    plate = clip(phone)
    [run] = queue(phone)["run_ids"]
    shown = phone.client.post(
        ATTEMPTS + "/draft-form", json={"planned_run_id": run, "result": "good"}
    ).json()
    assert shown["lines"][0]["spool"]["spool_id"] == str(phone.spools["Black A"])
    with phone.factory.begin() as session:
        other = add_spool(session, "Black B", 100)
        session.get_one(RunRow, UUID(run)).chosen_spools = [
            {"channel": 1, "spool_id": str(other), "approved": None}
        ]
    started = phone.client.post(
        f"/api/v1/planner/runs/{run}/record",
        json={
            "action": "started",
            "plate_id": str(plate),
            "basis": shown["basis"],
            "lines": [phone.line("Black A", None)],
        },
    )
    assert started.is_success, started.text
    assert started.json()["plan_changed_at_start"]
    [line] = phone.form(started.json()["id"])["lines"]
    assert line["spool"]["spool_id"] == str(phone.spools["Black A"])
    assert balance(phone)[0] == 100


def test_independent_model_suggests_its_last_spool(phone: Workshop) -> None:
    plate = clip(phone)
    phone.log(plate_id=str(plate), lines=[phone.line("Black A", "12.7")])
    result = phone.client.post(
        ATTEMPTS + "/draft-form",
        json={"model_id": str(phone.models["Clip"]), "result": "good", "outside_plan": True},
    )
    assert result.is_success, result.text
    [line] = result.json()["lines"]
    assert line["spool"]["spool_id"] == str(phone.spools["Black A"])
    assert line["estimate_g"] is None


def test_unknown_hand_log_does_not_claim_any_spool_on_reload(phone: Workshop) -> None:
    from filamentry.printer import service as printer
    from tests.pushed_ledger import store_pushed_ledger
    from tests.test_spools_support import add_spool

    with phone.factory.begin() as session:
        for colour in "BCDEFGH":
            label = f"Black {colour}"
            phone.spools[label] = add_spool(session, label, 100)
    before = {name: phone.free(name) for name in phone.spools}
    assert len(before) == 8
    saved = phone.log("unknown", lines=[phone.line(None, None, channel=None)])
    with phone.factory.begin() as session:
        store_pushed_ledger(session)
    assert {name: phone.free(name) for name in phone.spools} == before
    assert balance(phone) == tuple(map(Decimal, (100, 0, 100)))
    page = phone.client.get("/api/v1/filament").json()
    assert page["unassigned_print_ids"] == [saved["id"]]
    assert page["in_the_way"] == []
    with phone.factory() as session:
        for record in printer.unsettled_prints(session):
            assert not any(line.spools for line in record.filaments)


def test_independent_log_suggests_the_reservation_without_claiming_the_copy(
    phone: Workshop, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace
    from uuid import UUID

    from filamentry.core.plan_port import plan
    from tests.test_quick_scenes import queue
    from tests.test_spools_support import add_spool, hold, reserve

    plate = clip(phone)
    [run] = queue(phone)["run_ids"]
    with phone.factory.begin() as session:
        other = add_spool(session, "Black B", 100)
        reserve(session, hold(other, UUID(run), 29, 24))
    planned = SimpleNamespace(planned_run_id=UUID(run), is_demo=False)
    monkeypatch.setattr(plan(), "planned_plates", lambda session, ids: {plate: (planned,)})
    result = phone.client.post(
        ATTEMPTS + "/draft-form",
        json={"plate_id": str(plate), "result": "good", "outside_plan": True},
    )
    assert result.is_success, result.text
    [line] = result.json()["lines"]
    assert line["spool"]["spool_id"] == str(other)
    assert Decimal(line["estimate_g"]) == 24
    saved = phone.log(
        plate_id=str(plate),
        outside_plan=True,
        lines=[{"spool_id": str(other), "grams": "24", "channel": 1}],
    )
    assert saved["planned_run_id"] is None
    assert phone.net("Black A") == 100
    phone.spools["Black B"] = other
    assert phone.net("Black B") == 76
    assert phone.free("Black B").reserved_g == 29
