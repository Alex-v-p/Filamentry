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


@pytest.mark.parametrize(("after", "left"), [("0", 100), ("3", 97), (None, 100)])
def test_saved_answer_beats_the_logging_default(
    phone: Workshop, after: str | None, left: int
) -> None:
    saved = phone.log(
        lines=[
            phone.line("Black A", "12", after_weigh_in_g=after, part_after_unknown=after is None)
        ]
    )
    [line] = phone.form(saved["id"])["lines"]
    assert not line["question"]["counted_after"]
    changed = phone.confirm(
        saved["id"], patch=True, lines=[{"line_id": line["line_id"], "grams": "13"}]
    )
    [usage] = changed["usage_lines"]
    assert usage["after_weigh_in_g"] == after
    assert usage["part_after_unknown"] == (after is None)
    assert phone.net("Black A") == left
    assert phone.free("Black A").is_upper_bound == (after is None)


def test_each_line_orders_its_own_debit_and_undo(workshop: Workshop) -> None:
    saved = workshop.log(
        lines=[
            workshop.line("Black A", "12", after_weigh_in_g="3"),
            workshop.line("Black C", "9", channel=2),
        ]
    )
    assert (workshop.net("Black A"), workshop.net("Black C")) == (180, 167)
    by_name = {
        line["spool"]["label"]: line
        for line in workshop.form(saved["id"])["lines"]
        if line["spool"]
    }
    assert not by_name["Black A"]["question"]["counted_after"]
    assert by_name["Black C"]["question"]["counted_after"]
    changed = workshop.confirm(
        saved["id"], patch=True, lines=[{"line_id": by_name["Black C"]["line_id"], "grams": "11"}]
    )
    assert workshop.net("Black C") == 165
    assert workshop.undo(changed["undo_id"]).is_success
    assert (workshop.net("Black A"), workshop.net("Black C")) == (180, 167)


def test_logging_now_does_not_invent_a_start_for_later_swaps(workshop: Workshop) -> None:
    from uuid import UUID

    saved = workshop.log(
        printer_id=str(workshop.printer_id), lines=[workshop.line("Black A", "9", channel=None)]
    )
    assert workshop.net("Black A") == 174
    workshop.swap(1, "Black C", "18:10")
    workshop.read_usage_again(UUID(saved["id"]))
    assert workshop.is_held_whole("Black C")
    assert workshop.net("Black A") == 174
    assert saved["id"] in workshop.to_confirm()


def test_assigning_one_line_does_not_hold_spools_for_another(workshop: Workshop) -> None:
    before = workshop.free("Black C")
    saved = workshop.log(
        lines=[workshop.line(None, "9", channel=None), workshop.line(None, "4", channel=None)]
    )
    first, second = workshop.form(saved["id"])["saved"]["lines"]
    changed = workshop.confirm(
        saved["id"],
        patch=True,
        lines=[{"line_id": first["line_id"], "spool_id": str(workshop.spools["Black A"])}],
    )
    assert len(changed["usage_lines"]) == 2
    assert {line["line_id"]: line["grams"] for line in changed["usage_lines"]} == {
        first["line_id"]: "9",
        second["line_id"]: "4",
    }
    assert workshop.net("Black A") == 174
    assert workshop.free("Black C") == before
    from filamentry.printer import service as printer

    with workshop.factory() as session:
        for record in printer.unsettled_prints(session):
            for filament in record.filaments:
                assert all(
                    spool.spool_id == workshop.spools["Black A"] for spool in filament.spools
                )


@pytest.mark.parametrize("reserved", [False, True])
def test_same_colour_needs_keep_one_physical_choice_and_two_estimates(
    phone: Workshop, reserved: bool
) -> None:
    from tests.test_printer_results_support import key

    phone.model("Clip")
    if not reserved:
        phone.swap(1, None, "12:00")
    plate = phone.client.post(
        "/api/v1/imports/plates",
        json={
            "model_id": str(phone.models["Clip"]),
            "name": "Pair",
            "slicer_plate_id": "01",
            "contents": [{"revision_id": str(phone.revisions["Clip"]), "copies": 1}],
            "channels": [
                {"channel": n, "material": "PETG", "colour_name": "Black", "grams": g}
                for n, g in ((1, "2.1"), (2, "5.9"))
            ],
        },
        headers=key(),
    )
    assert plate.status_code == 201, plate.text
    plate_id = plate.json()["plate_id"]
    draft = {"plate_id": plate_id, "result": "good"}
    if reserved:
        from uuid import UUID

        from tests.test_quick_scenes import queue
        from tests.test_spools_support import hold, reserve

        [run] = queue(phone)["run_ids"]
        with phone.factory.begin() as session:
            reserve(session, hold(phone.spools["Black A"], UUID(run), 8, "5.9", channel=2))
        draft["planned_run_id"] = run
    response = phone.client.post(ATTEMPTS + "/draft-form", json=draft)
    assert response.is_success, response.text
    lines = response.json()["lines"]
    keys = [(line["spool"]["spool_id"], line["channel"]) for line in lines if line["spool"]]
    assert len(keys) == len(set(keys)) == 1
    assert lines[1 if reserved else 0]["spool"]["spool_id"] == str(phone.spools["Black A"])
    assert lines[0 if reserved else 1]["spool"] is None
    assert [Decimal(line["estimate_g"]) for line in lines] == [Decimal("2.1"), Decimal("5.9")]
    saved = phone.log(
        plate_id=plate_id,
        lines=[
            {
                "channel": r["channel"],
                "spool_id": (r["spool"] or {}).get("spool_id"),
                "grams": r["estimate_g"],
                "provenance": r["provenance"],
            }
            for r in lines
        ],
    )
    assert len(saved["usage_lines"]) == 2
    assert phone.net("Black A") == Decimal("94.1" if reserved else "97.9")


def test_activity_previews_the_real_print_undo_without_booking_it(phone: Workshop) -> None:
    plate = clip(phone)
    saved = phone.log(plate_id=str(plate), lines=[phone.line("Black A", "12")])

    def preview(event: str, expected: str) -> str:
        response = phone.client.get("/api/v1/activity/" + event + "/undo")
        assert response.is_success, response.text
        detail = str(response.json()["facts"]["detail"])
        assert expected in detail
        return detail

    before = phone.everything()
    assert "4 good pieces" in preview(saved["event_id"], "Black A goes back to 100 g")
    assert phone.everything() == before
    assert phone.net("Black A") == 88
    corrected = phone.confirm(saved["id"], patch=True, lines=[phone.line("Black A", "18")])
    preview(corrected["event_id"], "Black A goes back to 88 g")
    assert phone.net("Black A") == 82
    assert phone.client.get("/api/v1/activity/" + saved["event_id"] + "/undo").status_code == 409
    assert phone.undo(corrected["undo_id"]).is_success
    assert phone.net("Black A") == 88


def test_an_anonymous_line_is_not_evidence_for_a_swap_in_another_slot(workshop: Workshop) -> None:
    from uuid import UUID

    saved = workshop.log(
        printer_id=str(workshop.printer_id),
        started_at="18:01",
        ended_at="18:40",
        lines=[workshop.line("Black A", "9", channel=None), workshop.line(None, "4", channel=None)],
    )
    before = workshop.free("Black C")
    assert not workshop.is_held_whole("Black C")
    workshop.swap(2, "Black C", "18:10")
    workshop.read_usage_again(UUID(saved["id"]))
    assert workshop.free("Black C") == before
    assert workshop.net("Black A") == 174


def test_anonymous_grams_can_share_a_measured_difference(phone: Workshop) -> None:
    from sqlalchemy import select

    from filamentry.spools import service as spools
    from filamentry.spools.models import WeighIn
    from tests.test_spools_support import add_spool

    with phone.factory.begin() as session:
        b = phone.spools["Black B"] = add_spool(session, "Black B", 100)
    phone.log(
        started_at="10:00",
        ended_at="11:00",
        lines=[phone.line("Black A", "9"), phone.line(None, "4", channel=None)],
    )
    assert phone.free("Black B").free_g == 100
    phone.log(
        started_at="12:00", ended_at="13:00", lines=[phone.line("Black B", None, channel=None)]
    )
    phone.weigh("Black B", 76, "14:00")
    with phone.factory() as session:
        reading = session.scalars(
            select(WeighIn).where(WeighIn.spool_id == b).order_by(WeighIn.place_at.desc())
        ).first()
        assert reading and spools.measured_use(session, reading.id) is None


def test_print_undo_previews_shortage_against_unchanged_reservation(phone: Workshop) -> None:
    from uuid import uuid4

    from tests.test_spools_support import hold, reserve

    saved = phone.log(lines=[phone.line("Black A", "20")])
    corrected = phone.confirm(saved["id"], patch=True, lines=[phone.line("Black A", "5")])
    with phone.factory.begin() as session:
        reserve(session, hold(phone.spools["Black A"], uuid4(), 90, 80))
    assert balance(phone) == (Decimal(95), Decimal(90), Decimal(5))
    before = phone.everything()
    response = phone.client.get("/api/v1/activity/" + corrected["event_id"] + "/undo")
    assert response.is_success, response.text
    detail = response.json()["facts"]["detail"]
    assert "Black A goes back to 80 g" in detail and "10 g short" in detail
    assert phone.everything() == before
