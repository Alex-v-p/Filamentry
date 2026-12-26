"""Only confirming says how an unseen end went; a merge confirms nothing (I362, I425)."""

import pytest
from fastapi.testclient import TestClient

from filamentry.alerts.contracts import AlertCategory
from filamentry.printer.contracts import PrinterStatus
from tests.test_printer_fixes_support import confirm, log_print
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


def test_the_unknown_end_stays_open_after_a_merge_until_the_result_is_confirmed(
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
    waiting = merged.json()
    assert (waiting["state"], waiting["owner_result"]) == ("ended_unknown", None)
    [still_asking] = incidents_of(bench.factory, AlertCategory.PRINT_ENDED_UNKNOWN)
    assert still_asking.handled_at is None

    confirmed = confirm(client, waiting, result="good")

    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["owner_result"] == "good"
    [answered] = incidents_of(bench.factory, AlertCategory.PRINT_ENDED_UNKNOWN)
    assert answered.handled_at is not None
