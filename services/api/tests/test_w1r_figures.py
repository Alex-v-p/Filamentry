"""A typed 0 g is no figure: no plate uses nothing (rest of I263)."""

from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.imports.contracts import ChannelRequirement
from filamentry.imports.values import total_of
from tests.test_printer_fixes_support import add_model


def _channels(*grams: str | None) -> list[dict[str, Any]]:
    return [{"channel": number, "grams": value} for number, value in enumerate(grams, start=1)]


@pytest.mark.postgres
@pytest.mark.parametrize(
    "figures",
    [
        {"total_grams": "0"},
        {"total_grams": "0.000", "channels": _channels("12")},
        {"channels": _channels("0")},
        {"channels": _channels("0", "0"), "duration_s": 3600},
        {"channels": _channels("0"), "total_grams": "12"},
    ],
)
def test_a_plate_that_would_use_nothing_is_refused(
    client: TestClient, session_factory: sessionmaker[Session], figures: dict[str, Any]
) -> None:
    model_id, _ = add_model(session_factory)
    plate = {"model_id": str(model_id), "name": "Plate 1"}
    assert client.post("/api/v1/imports/plates", json={**plate, **figures}).status_code == 422

    plate_id = client.post("/api/v1/imports/plates", json=plate).json()["plate_id"]
    refused = client.post(f"/api/v1/imports/plates/{plate_id}/estimates", json=figures)

    assert refused.status_code == 422
    assert client.get(f"/api/v1/imports/plates/{plate_id}").json()["estimate_id"] is None


@pytest.mark.postgres
def test_a_filament_that_is_not_used_can_still_be_typed_as_0(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    model_id, _ = add_model(session_factory)
    body = {"model_id": str(model_id), "name": "Plate 1", "channels": _channels("0", "12")}

    created = client.post("/api/v1/imports/plates", json=body)

    assert created.status_code == 201
    assert created.json()["total_grams"] == "12"


@pytest.mark.parametrize(("grams", "expected"), [("12", Decimal(12)), (None, None)])
def test_a_total_of_0_that_was_saved_before_counts_as_unknown(
    grams: str | None, expected: Decimal | None
) -> None:
    used = None if grams is None else Decimal(grams)
    channel = ChannelRequirement(1, "PLA", None, None, used)

    assert total_of(Decimal(0), [channel]) == expected
