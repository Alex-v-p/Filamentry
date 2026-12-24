"""Merging says how an unseen end went, also without grams (I425, N1)."""

import pytest
from fastapi.testclient import TestClient

from filamentry.alerts.contracts import AlertCategory
from filamentry.printer.contracts import PrinterStatus
from tests.test_printer_fixes_support import log_print
from tests.test_printer_support import (
    Bench,
    Others,
    bench,
    incidents_of,
    look,
    others,
    printer_settings,
)

__all__ = ["bench", "others", "printer_settings"]

pytestmark = [pytest.mark.postgres, pytest.mark.usefixtures("printer_settings")]

ATTEMPTS = "/api/v1/printer/attempts"


def test_merging_with_a_hand_logged_result_handles_the_unknown_end(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0))
    bench.see(look(300, PrinterStatus.IDLE))
    [observed] = client.get(ATTEMPTS).json()["items"]
    manual = log_print(
        client,
        name="Bracket",
        printer_id=observed["printer_id"],
        started_at=look(0).observed_at.isoformat(),
        ended_at=look(200).observed_at.isoformat(),
    )
    [asking] = incidents_of(bench.factory, AlertCategory.PRINT_ENDED_UNKNOWN)
    assert asking.handled_at is None

    merged = client.post(
        f"{ATTEMPTS}/{manual['id']}/merge",
        json={"version": manual["version"], "other_attempt_id": observed["id"]},
    )

    assert merged.status_code == 200, merged.text
    assert merged.json()["state"] == "succeeded"
    [answered] = incidents_of(bench.factory, AlertCategory.PRINT_ENDED_UNKNOWN)
    assert answered.handled_at is not None
