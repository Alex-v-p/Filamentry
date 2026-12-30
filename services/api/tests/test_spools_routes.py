"""The spools API as the web app uses it."""

from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.database import unit_of_work
from filamentry.main import create_app
from tests.test_spools_support import (
    AFTER_PRINT,
    WEIGHED_AT,
    add_spool,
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
        # Weighed on a day in January 2026, more than 30 days ago.
        "amount_state": "old_reading",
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


def test_the_writes_that_pass_by_a_question_are_gone() -> None:
    """The ``filament`` routes do these, and ask first."""
    writes = {
        (method.upper(), path.removeprefix(SPOOLS))
        for path, operations in create_app().openapi()["paths"].items()
        for method in operations
        if method != "get" and path.startswith(SPOOLS)
    }

    assert writes == {
        ("POST", ""),
        ("PUT", "/settings"),
        ("PUT", "/{spool_id}"),
        ("PUT", "/{spool_id}/tare"),
        ("POST", "/{spool_id}/tare/preview"),
        ("POST", "/{spool_id}/adjustments"),
    }


def test_a_correction_is_no_adjustment(client: TestClient, black_b: dict[str, Any]) -> None:
    url = f"{SPOOLS}/{black_b['id']}"
    change = {"kind": "correction", "grams": "100"}
    refused = client.post(f"{url}/adjustments", headers=_key(), json=change)

    assert refused.status_code == 422
    # Quick writes return the Undo event in addition to the complete read view.
    expected = black_b.copy()
    assert expected.pop("event_id")
    assert client.get(url).json() == expected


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


def test_the_low_stock_setting_picks_the_spools(
    client: TestClient, black_b: dict[str, Any]
) -> None:
    settings = client.get(f"{SPOOLS}/settings").json()
    changed = client.put(
        f"{SPOOLS}/settings", json={"low_stock_g": "200", "version": settings["version"]}
    )

    assert changed.json()["low_stock_g"] == "200"
    assert client.get(SPOOLS, params={"low_stock_only": True}).json()["total"] == 1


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
    assert usage["cost"] == {"known_cost": "0.88", "complete": True, "is_minimum": False}
    assert client.get(f"{SPOOLS}/attempts/{uuid4()}/usage").status_code == 404
    assert client.get(f"{SPOOLS}/{uuid4()}").json()["code"] == "spool_not_found"


def test_a_time_without_a_timezone_is_refused(client: TestClient, black_b: dict[str, Any]) -> None:
    change = {
        "kind": "disposal",
        "grams": "5",
        "occurred_at": AFTER_PRINT.replace(tzinfo=None).isoformat(),
    }
    url = f"{SPOOLS}/{black_b['id']}/adjustments"

    assert client.post(url, headers=_key(), json=change).status_code == 422
