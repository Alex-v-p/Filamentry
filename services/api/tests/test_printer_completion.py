"""Matching, logging by hand and confirming a print (H10, H11, H12, A52-A54, A58, A59, A61)."""

from dataclasses import replace
from decimal import Decimal
from io import BytesIO
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from filamentry.imports.contracts import MatchCandidate
from filamentry.printer.contracts import PrinterStatus
from tests.test_printer_support import (
    Bench,
    Others,
    attempts_of,
    bench,
    look,
    others,
    printer_settings,
)

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings"]

ATTEMPTS = "/api/v1/printer/attempts"


def _key(name: str | None = None) -> dict[str, str]:
    return {"Idempotency-Key": name or str(uuid4())}


def _log(client: TestClient, **body: Any) -> dict[str, Any]:
    response = client.post(ATTEMPTS, json={"status": "finished", **body}, headers=_key())
    assert response.status_code == 201, response.text

    attempt: dict[str, Any] = response.json()

    return attempt


def _confirm(
    client: TestClient, attempt: dict[str, Any], key: str | None = None, **body: Any
) -> Any:
    return client.post(
        f"{ATTEMPTS}/{attempt['id']}/confirm",
        json={"version": attempt["version"], **body},
        headers=_key(key),
    )


def _line(spool: UUID | None, grams: str | None, channel: int = 1) -> dict[str, Any]:
    return {"spool_id": spool and str(spool), "channel": channel, "grams": grams}


def _counts(attempt: dict[str, Any], good: int, failed: int) -> list[dict[str, Any]]:
    revision = attempt["contents"][0]["revision_id"]

    return [{"revision_id": revision, "good": good, "failed": failed}]


def _candidate(plate_id: UUID, *, exact: bool) -> MatchCandidate:
    return MatchCandidate(
        plate_id=plate_id,
        slice_id=None,
        revision_ids=(),
        score=0.9,
        exact=exact,
        reasons=("same name",),
    )


def test_only_one_exact_payload_is_matched_by_itself(bench: Bench, others: Others) -> None:
    exact = others.add_plate((uuid4(), 2), grams=("41.71",))
    others.candidates = [_candidate(exact, exact=False)]
    bench.see(look(0, job="a"))
    others.candidates = [_candidate(exact, exact=True)]
    bench.see(look(10, job="b", progress=0.5))

    ambiguous, certain = attempts_of(bench.factory)
    assert (ambiguous.plate_id, certain.plate_id) == (None, exact)


def test_a_match_can_be_answered_confirmed_again_and_undone(
    client: TestClient, others: Others
) -> None:
    plate = others.add_plate((uuid4(), 2), grams=("41.71",))
    attempt = _log(client, name="From Orca")
    url = f"{ATTEMPTS}/{attempt['id']}/match"

    outside = client.put(url, json={"version": attempt["version"], "not_in_library": True}).json()
    assert outside["match"]["method"] == "not_in_library"
    assert outside["contents"] == []

    matched = client.put(url, json={"version": outside["version"], "plate_id": str(plate)}).json()
    counted = _confirm(client, matched, contents=_counts(matched, 2, 0)).json()
    again = client.put(url, json={"version": counted["version"], "plate_id": str(plate)}).json()
    assert again["contents"][0]["good"] == 2

    undone = client.post(f"{url}/undo", json={"version": again["version"]}).json()
    assert undone["plate_id"] is None and undone["contents"] == []
    # A58: the good copies leave the library's count.
    assert others.facts[UUID(attempt["id"])] == []


def test_counted_copies_settle_once_and_can_be_corrected(
    client: TestClient, others: Others
) -> None:
    plate = others.add_plate((uuid4(), 2), grams=("41.71",))
    spool = uuid4()
    attempt = _log(client, plate_id=str(plate))
    body = {"contents": _counts(attempt, 1, 1), "lines": [_line(spool, "41.71")]}

    first = _confirm(client, attempt, key="settle-once", **body)
    repeated = _confirm(client, attempt, key="settle-once", **body)
    assert first.status_code == repeated.status_code == 200
    assert len(others.settlements) == 1
    (fact,) = others.facts[UUID(attempt["id"])]
    assert (fact.copies_good, fact.copies_failed, fact.grams) == (1, 1, Decimal("41.71"))

    _confirm(client, repeated.json(), contents=_counts(attempt, 2, 0))
    (fact,) = others.facts[UUID(attempt["id"])]
    assert (fact.copies_good, fact.copies_failed, fact.grams) == (2, 0, Decimal("41.71"))
    assert len(others.settlements) == 1


def test_counts_cannot_exceed_the_copies_on_the_plate(client: TestClient, others: Others) -> None:
    plate = others.add_plate((uuid4(), 2), grams=("41.71",))
    attempt = _log(client, plate_id=str(plate))

    assert _confirm(client, attempt, contents=_counts(attempt, 2, 1)).status_code == 422


def test_nothing_is_counted_before_the_owner_says_so(client: TestClient, others: Others) -> None:
    plate = others.add_plate((uuid4(), 2), grams=("41.71",))

    finished = _log(client, plate_id=str(plate))
    failed = _log(client, plate_id=str(plate), status="failed")

    assert [finished["contents"][0][name] for name in ("good", "failed")] == [None, None]
    assert (finished["contents"][0]["proposed_good"], failed["contents"][0]["proposed_good"]) == (
        2,
        0,
    )
    assert others.facts == {}


def test_an_attempt_keeps_the_contents_it_was_printed_with(
    client: TestClient, others: Others
) -> None:
    revision = uuid4()
    plate = others.add_plate((revision, 2), grams=("41.71",))
    attempt = _log(client, plate_id=str(plate))
    others.plates[plate] = replace(others.plates[plate], contents=())

    seen = client.get(f"{ATTEMPTS}/{attempt['id']}").json()

    assert [(item["revision_id"], item["copies"]) for item in seen["contents"]] == [
        (str(revision), 2)
    ]


def test_unknown_plate_contents_report_nothing(client: TestClient, others: Others) -> None:
    plate = others.add_plate((uuid4(), 2), grams=("41.71",))
    others.plates[plate] = replace(others.plates[plate], contents_known=False)
    attempt = _log(client, plate_id=str(plate))

    _confirm(client, attempt, lines=[_line(uuid4(), "41.71")])

    assert attempt["contents"] == []
    assert others.facts[UUID(attempt["id"])] == []


def test_a_shared_plate_has_only_a_total(client: TestClient, others: Others) -> None:
    plate = others.add_plate((uuid4(), 1), (uuid4(), 1), grams=("30",))
    attempt = _log(client, plate_id=str(plate))

    _confirm(client, attempt, lines=[_line(uuid4(), "30")])

    assert [(fact.grams, fact.plate_grams) for fact in others.facts[UUID(attempt["id"])]] == [
        (None, Decimal("30")),
        (None, Decimal("30")),
    ]


def test_an_unknown_line_leaves_the_print_partly_settled(
    client: TestClient, others: Others
) -> None:
    plate = others.add_plate((uuid4(), 1), grams=("15", "5"))
    attempt = _log(client, plate_id=str(plate))

    saved = _confirm(
        client, attempt, lines=[_line(uuid4(), "15"), _line(uuid4(), None, channel=2)]
    ).json()

    assert saved["usage_confirmed"] and not saved["settlement_complete"]
    assert saved["usage_lines"][1]["grams"] is None
    waiting = client.get(f"{ATTEMPTS}/to-confirm").json()["items"]
    assert [item["id"] for item in waiting] == [attempt["id"]]
    assert others.facts[UUID(attempt["id"])][0].grams is None


def test_accepting_estimates_takes_only_complete_finished_prints(
    client: TestClient, others: Others
) -> None:
    printer_free = others.add_plate((uuid4(), 1), grams=("12.7",))
    finished = _log(client, plate_id=str(printer_free))
    failed = _log(client, plate_id=str(printer_free), status="failed")
    assert failed["suggested_lines"][0]["suggested_g"] is None
    assert finished["suggested_lines"][0]["suggested_g"] == "12.7"

    result = client.post(f"{ATTEMPTS}/accept-estimates", headers=_key()).json()

    # Without a printer nobody knows which spool was in the slot.
    assert result["accepted"] == []
    assert {item["reason"] for item in result["skipped"]} == {
        "estimate_incomplete",
        "needs_your_input",
    }


def test_accepting_estimates_uses_the_spool_that_was_loaded(
    client: TestClient, bench: Bench, others: Others
) -> None:
    plate = others.add_plate((uuid4(), 2), grams=("41.71",))
    others.candidates = [_candidate(plate, exact=True)]
    others.slots = {1: uuid4()}
    bench.see(look(0))
    bench.see(look(60, PrinterStatus.FINISHED, progress=100))

    result = client.post(f"{ATTEMPTS}/accept-estimates", headers=_key("accept-all")).json()
    client.post(f"{ATTEMPTS}/accept-estimates", headers=_key("accept-all"))

    assert len(result["accepted"]) == 1
    (settlement,) = others.settlements
    assert [(line.spool_id, line.grams) for line in settlement.lines] == [
        (others.slots[1], Decimal("41.71"))
    ]


def test_a_running_print_is_settled_only_with_an_outcome(
    client: TestClient, others: Others
) -> None:
    attempt = _log(client, name="Bracket", status="started")

    assert _confirm(client, attempt).json()["code"] == "still_running"
    assert _confirm(client, attempt, outcome="failed").json()["state"] == "failed"


def test_logging_needs_a_plate_or_a_name_and_runs_once(client: TestClient, others: Others) -> None:
    assert client.post(ATTEMPTS, json={"status": "finished"}, headers=_key()).status_code == 422

    for _ in range(2):
        client.post(
            ATTEMPTS, json={"status": "finished", "name": "Clip"}, headers=_key("log-the-clip")
        )

    assert client.get(ATTEMPTS).json()["total"] == 1


def test_imported_history_never_touches_a_spool(client: TestClient, others: Others) -> None:
    attempt = _log(client, name="Rail", status="failed", imported=True, history_grams="23.1")

    assert _confirm(client, attempt, lines=[_line(uuid4(), "23.1")]).status_code == 422
    assert client.get(f"{ATTEMPTS}/to-confirm").json()["total"] == 0
    assert others.settlements == []


def test_merging_keeps_one_print_and_it_is_not_observed_again(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0))
    printer = client.get("/api/v1/printer/printers").json()["items"][0]
    observed = client.get(ATTEMPTS).json()["items"][0]
    # Logged with the printer's clock, which the test keeps in the past.
    manual = _log(
        client,
        name="Bracket",
        printer_id=printer["id"],
        started_at=look(0).observed_at.isoformat(),
        ended_at=look(600).observed_at.isoformat(),
    )
    # The overlap is proposed; nothing is merged by itself.
    listed = client.get(ATTEMPTS).json()
    assert listed["total"] == 2 and manual["merge_candidates"] == [observed["id"]]

    settled = _confirm(client, manual, lines=[_line(uuid4(), "10")]).json()

    merged = client.post(
        f"{ATTEMPTS}/{settled['id']}/merge",
        json={"version": settled["version"], "other_attempt_id": observed["id"]},
    )
    bench.see(look(700))

    assert merged.status_code == 200, merged.text
    assert client.get(ATTEMPTS).json()["total"] == 1
    assert merged.json()["usage_confirmed"]


def test_a_photo_is_kept_and_must_be_a_picture(client: TestClient, others: Others) -> None:
    attempt = _log(client, name="Clip")
    url = f"/api/v1/printer/uploads/attempts/{attempt['id']}/photo"
    data = {"version": str(attempt["version"])}

    refused = client.put(url, data=data, files={"photo": ("a.svg", BytesIO(b"<svg/>"))})
    saved = client.put(
        url, data=data, files={"photo": ("a.png", BytesIO(b"\x89PNG\r\n\x1a\nsynthetic"))}
    )

    assert refused.status_code == 422
    assert saved.json()["has_photo"]
    photo = client.get(f"{ATTEMPTS}/{attempt['id']}/photo")
    assert photo.headers["content-type"] == "image/png"
