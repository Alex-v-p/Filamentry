"""The spools API as the web app uses it."""

from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.database import unit_of_work
from tests.test_spools_support import (
    AFTER_PRINT,
    WEIGHED_AT,
    add_spool,
    count_events,
    settle,
    used,
)

pytestmark = pytest.mark.postgres

SPOOLS = "/api/v1/spools"


def _key() -> dict[str, str]:
    return {"Idempotency-Key": f"key-{uuid4()}"}


@pytest.fixture
def black_b(client: TestClient) -> dict[str, Any]:
    response = client.post(
        SPOOLS,
        headers=_key(),
        json={
            "label": "Black B",
            "material": "PETG",
            "colour_name": "Black",
            "colour_hex": "#1A1A1A",
            "reading": {
                "gross_g": "359",
                "tare_g": "201",
                "measured_at": WEIGHED_AT.isoformat(),
            },
        },
    )
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()

    return body


def test_an_added_spool_shows_each_weight_separately(
    client: TestClient, black_b: dict[str, Any]
) -> None:
    shown = client.get(f"{SPOOLS}/{black_b['id']}").json()
    expected = {
        "code": "B-01",
        "colour_hex": "#1a1a1a",
        "amount_state": "measured",
        "gross_g": "359",
        "tare_g": "201",
        "net_g": "158",
        "reserved_g": "0",
        "available_g": "158",
        "expected_leftover_g": "158",
        "price": None,
    }

    assert expected.items() <= shown.items()
    assert client.get(SPOOLS).json() == {"items": [shown], "total": 1, "limit": 50, "offset": 0}


def test_unknown_amounts_are_null_and_never_zero(client: TestClient) -> None:
    created = client.post(
        SPOOLS, headers=_key(), json={"label": "Mystery", "material": "PLA"}
    ).json()

    assert created["amount_state"] == "unknown"
    assert [created[name] for name in ("net_g", "available_g", "gross_g")] == [None] * 3


def test_t4_saving_a_weigh_in_twice_adds_one(
    client: TestClient, black_b: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    url = f"{SPOOLS}/{black_b['id']}/weigh-ins"
    reading = {"gross_g": "312"}
    preview = client.post(f"{url}/preview", json=reading).json()

    assert (preview["net_g"], preview["delta_g"]) == ("111", "-47")

    key = _key()
    first = client.post(url, headers=key, json=reading)
    second = client.post(url, headers=key, json=reading)

    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()

    with session_factory() as session:
        assert count_events(session, "spool.weighed") == 1

    refused = client.post(url, headers=_key(), json={"gross_g": "190"})

    assert (refused.status_code, refused.json()["code"]) == (422, "below_empty_weight")


def test_a_consequential_request_needs_a_key(client: TestClient, black_b: dict[str, Any]) -> None:
    response = client.post(f"{SPOOLS}/{black_b['id']}/weigh-ins", json={"gross_g": "312"})

    assert response.status_code == 422


def test_a_disposal_shows_up_in_the_balance_and_the_ledger(
    client: TestClient, black_b: dict[str, Any]
) -> None:
    url = f"{SPOOLS}/{black_b['id']}"
    change = {"kind": "disposal", "grams": "8.5", "reason": "Tangled"}
    adjusted = client.post(f"{url}/adjustments", headers=_key(), json=change)

    assert (adjusted.status_code, adjusted.json()["net_g"]) == (201, "149.5")

    balance = client.get(f"{url}/balance").json()

    assert balance["anchor"]["balance_g"] == "158"
    assert [step["grams"] for step in balance["counted"]] == ["-8.5"]
    assert client.get(f"{url}/ledger", params={"limit": 1}).json()["total"] == 2


def test_a_tare_is_previewed_and_corrected(client: TestClient, black_b: dict[str, Any]) -> None:
    url = f"{SPOOLS}/{black_b['id']}/tare"
    preview = client.post(f"{url}/preview", json={"tare_g": "211"}).json()

    assert (preview["previous_net_g"], preview["net_g"]) == ("158", "148")
    assert client.get(f"{SPOOLS}/{black_b['id']}").json()["net_g"] == "158"

    client.put(url, json={"tare_g": "211"})

    assert client.get(f"{SPOOLS}/{black_b['id']}").json()["net_g"] == "148"


def test_t5_slots_are_assigned_and_double_use_is_refused(
    client: TestClient, black_b: dict[str, Any]
) -> None:
    slot = {"printer_id": str(uuid4()), "slot_kind": "feeder", "channel": 2}
    loaded = client.put(f"{SPOOLS}/slots", json={**slot, "spool_id": black_b["id"]})
    twice = client.put(f"{SPOOLS}/slots", json={**slot, "channel": 1, "spool_id": black_b["id"]})
    listed = client.get(f"{SPOOLS}/slots", params={"printer_id": slot["printer_id"]}).json()

    assert loaded.json()["changed"]
    assert (twice.status_code, twice.json()["code"]) == (409, "spool_in_other_slot")
    assert [(item["channel"], item["spool_id"]) for item in listed["slots"]] == [(2, black_b["id"])]

    assert client.post(f"{SPOOLS}/slots/clear", json=slot).json() == {"changed": True}


def test_settings_and_retiring(client: TestClient, black_b: dict[str, Any]) -> None:
    settings = client.get(f"{SPOOLS}/settings").json()
    changed = client.put(
        f"{SPOOLS}/settings", json={"low_stock_g": "200", "version": settings["version"]}
    )

    assert changed.json()["low_stock_g"] == "200"
    assert client.get(SPOOLS, params={"low_stock_only": True}).json()["total"] == 1

    assert client.post(f"{SPOOLS}/{black_b['id']}/retire").json()["retired_at"] is not None
    assert client.get(SPOOLS).json()["total"] == 0
    assert client.post(f"{SPOOLS}/{black_b['id']}/restore").json()["retired_at"] is None


def test_an_edit_sends_the_version_it_read(client: TestClient, black_b: dict[str, Any]) -> None:
    url = f"{SPOOLS}/{black_b['id']}"
    fields = {"label": "Black B", "material": "PETG", "price": "19.95", "bought_net_g": "1000"}
    edit = {**fields, "version": black_b["version"]}

    assert client.put(url, json=edit).json()["price"] == "19.95"

    outdated = client.put(url, json={**edit, "price": "20"})

    assert (outdated.status_code, outdated.json()["code"]) == (409, "changed_elsewhere")


def test_the_usage_of_a_print_can_be_read_back(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    attempt_id = uuid4()

    with unit_of_work(session_factory) as session:
        spool_id = add_spool(session, price="20.00", bought_net_g="1000")
        settle(session, attempt_id, [used(spool_id, 44)])

    usage = client.get(f"{SPOOLS}/attempts/{attempt_id}/usage").json()

    assert usage["complete"]
    assert [line["grams"] for line in usage["lines"]] == ["44"]
    assert usage["cost"] == {"known_cost": "0.88", "complete": True}
    assert client.get(f"{SPOOLS}/attempts/{uuid4()}/usage").status_code == 404
    assert client.get(f"{SPOOLS}/{uuid4()}").json()["code"] == "spool_not_found"


def test_a_time_without_a_timezone_is_refused(client: TestClient, black_b: dict[str, Any]) -> None:
    naive = {"gross_g": "312", "measured_at": AFTER_PRINT.replace(tzinfo=None).isoformat()}
    response = client.post(f"{SPOOLS}/{black_b['id']}/weigh-ins/preview", json=naive)

    assert response.status_code == 422
