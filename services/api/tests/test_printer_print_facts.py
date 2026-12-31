"""What the prints pages say about one print and the list: cost, pictures, "done about", what
removing does, and the note about colour-change waste."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from filamentry.activity.contracts import OWNER
from filamentry.core.settings import get_settings
from filamentry.core.signals import SignalState
from filamentry.printer import service as printer_service
from filamentry.spools import service as spools
from filamentry.spools.usage_report import cost_text, filament_cost
from tests.test_printer_results_support import Workshop, workshop
from tests.test_printer_support import (
    Bench,
    Others,
    bench,
    look,
    others,
    printer_settings,
    reading,
    replay_requests,
)

__all__ = ["bench", "others", "printer_settings", "replay_requests", "workshop"]

URL = "/api/v1/printer"


def test_the_cost_is_unrounded_and_unknown_without_a_price_or_grams() -> None:
    price, full, grams = Decimal("21.99"), Decimal(1000), Decimal("12.7")

    assert filament_cost(price, full, grams) == Decimal("0.279273")
    assert filament_cost(None, full, grams) is None
    assert filament_cost(price, full, None) is None
    assert filament_cost(price, None, grams) is None
    assert cost_text(Decimal("0.2")) == "0.20"
    assert cost_text(Decimal("0.0033")) == "0.0033"


def _open(workshop: Workshop, attempt_id: UUID | str) -> dict[str, Any]:
    response = workshop.client.get(f"{URL}/prints/{attempt_id}")
    assert response.status_code == 200, response.text
    found: dict[str, Any] = response.json()

    return found


def _price(workshop: Workshop, spool: str, price: str) -> None:
    with workshop.factory.begin() as session:
        spool_id = workshop.spools[spool]
        details = spools.get_spool(session, spool_id)
        bought = replace(details.description, price=Decimal(price), bought_net_g=Decimal(1000))
        spools.update_spool(session, OWNER, spool_id, bought, version_read=details.version)


@pytest.mark.postgres
def test_each_filament_has_its_cost_in_the_answers(workshop: Workshop) -> None:
    _price(workshop, "Black A", "20")
    lines = [workshop.line("Black A", "10"), workshop.line("White", "5", channel=2)]
    logged = workshop.log(name="Hook", started_at="19:00", ended_at="19:30", lines=lines)
    found = _open(workshop, logged["id"])

    assert [(line["spool"]["label"], line["cost"]) for line in found["cost_lines"]] == [
        ("Black A", "0.20"),
        ("White", None),
    ]
    assert (found["cost"], found["cost_is_minimum"]) == ("0.20", True)
    assert [line["is_minimum"] for line in found["cost_lines"]] == [False, False]

    [row] = workshop.client.get(f"{URL}/prints").json()["items"]
    assert (row["cost"], row["cost_is_minimum"], row["picture_file_id"]) == ("0.20", True, None)


@pytest.mark.postgres
def test_a_line_says_when_its_grams_and_cost_are_only_a_part(workshop: Workshop) -> None:
    _price(workshop, "Black A", "21.99")
    _price(workshop, "White", "20")
    lines = [
        # Only what came off after a weighing is known.
        workshop.line("Black A", None, after_weigh_in_g="6"),
        workshop.line("White", "12.7", channel=2),
    ]
    workshop.weigh("Black A", 180, "19:10")
    logged = workshop.log(name="Hook", started_at="19:00", ended_at="19:30", lines=lines)
    found = _open(workshop, logged["id"])

    assert [(line["grams"], line["cost"], line["is_minimum"]) for line in found["cost_lines"]] == [
        ("6", "0.13194", True),
        ("12.7", "0.254", False),
    ]
    # ``cost`` stays in cents for the pages that show it as it comes.
    assert (found["cost"], found["cost_exact"], found["cost_is_minimum"]) == (
        "0.39",
        "0.38594",
        True,
    )


@pytest.mark.postgres
def test_a_linked_print_names_its_model(workshop: Workshop) -> None:
    model_id = workshop.model("Clip")
    plate = workshop.plate("Clip", "01", "8")
    printed = workshop.observed("Clip", started="19:00", ended="19:30", plate_id=plate)

    assert workshop.get(printed)["model_id"] == str(model_id)


@pytest.mark.postgres
def test_what_removing_a_logged_print_would_do(workshop: Workshop) -> None:
    lines = [workshop.line("Black A", "10")]
    logged = workshop.log(name="Hook", started_at="19:00", ended_at="19:30", lines=lines)
    before = workshop.free("Black A")
    removal = _open(workshop, logged["id"])["removal"]

    assert [(one["spool"]["label"], one["grams"]) for one in removal["returned"]] == [
        ("Black A", "10")
    ]
    assert (removal["unchanged"], removal["opens_plate"]) == ([], False)
    # Only looking changes nothing.
    assert workshop.free("Black A") == before

    workshop.weigh("Black A", 160, "22:30")
    removal = _open(workshop, logged["id"])["removal"]

    assert removal["returned"] == []
    assert [one["net_g"] for one in removal["unchanged"]] == ["160"]


@pytest.mark.postgres
def test_a_confirmed_print_keeps_the_note_about_colour_change_waste(workshop: Workshop) -> None:
    workshop.model("Label")
    plate = workshop.two_colour_plate("Label", "01")
    label = workshop.observed("Label", 1, 2, started="19:00", ended="20:00", plate_id=plate)
    workshop.leave_out_waste(label)
    workshop.accept()

    assert [line["waste_missing"] for line in workshop.form(label)["lines"]] == [True, True]

    typed = [workshop.line("Black A", "3"), workshop.line("White", "6", channel=2)]
    workshop.confirm(label, lines=typed, corrects=workshop.get(label)["settlement_number"])

    assert [line["waste_missing"] for line in workshop.form(label)["lines"]] == [False, False]


@pytest.mark.postgres
def test_done_about_stands_only_while_the_printer_says_it(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, bench: Bench, others: Others
) -> None:
    monkeypatch.setenv("FILAMENTRY_CC2_ENABLED", "true")
    get_settings.cache_clear()
    bench.see(look(0, progress=24, remaining=3600))
    page = client.get(f"{URL}/page").json()
    attempt_id = page["headline"]["id"]
    printing = client.get(f"{URL}/prints/{attempt_id}").json()

    assert printing["finish_at"] == page["printer"]["printer_eta_at"]
    assert printing["finish_at"] is not None

    bench.clock_ahead += timedelta(seconds=31)
    lost = client.get(f"{URL}/prints/{attempt_id}").json()
    stale = client.get(f"{URL}/page").json()["printer"]

    assert (lost["remaining_s"], lost["finish_at"]) == (None, None)
    assert stale["remaining_s"]["state"] == "stale"
    assert stale["printer_eta_at"] is None


@pytest.mark.postgres
def test_a_reading_that_is_no_longer_reported_stays_unknown(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0, remaining=3600))
    missing = look(5, remaining=None, nozzle=None)
    unknown = reading(None, missing.observed_at, SignalState.UNKNOWN)
    bench.see(missing.model_copy(update={"remaining_s": unknown, "nozzle_c": unknown}))
    bench.clock_ahead += timedelta(seconds=40)
    [printer] = client.get(f"{URL}/printers").json()["items"]

    for field in ("remaining_s", "nozzle_c"):
        assert (printer[field]["state"], printer[field]["value"]) == ("unknown", None)

    assert printer["printer_eta_at"] is None


@pytest.mark.postgres
def test_the_planner_only_gets_an_eta_from_fresh_remaining_time(
    bench: Bench, others: Others
) -> None:
    first = look(0, remaining=3600)
    bench.see(first)

    with bench.factory() as session:
        [running] = printer_service.active_attempts(session)
        assert running.expected_finish_at == first.observed_at + timedelta(hours=1)

    bench.clock_ahead += timedelta(seconds=31)

    with bench.factory() as session:
        [running] = printer_service.active_attempts(session)
        assert running.expected_finish_at is None

    bench.see(look(35))
    with bench.factory() as session:
        [running] = printer_service.active_attempts(session)
        assert running.expected_finish_at is None
