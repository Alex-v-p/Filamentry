"""What happened during a print: one row per gap, pause, change or error (D6, "One print and all
prints"; criteria 5, 17 and 47)."""

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.alerts.models import PrinterLook
from filamentry.printer import merged_records
from filamentry.printer import service as printer_service
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import PrinterObservation, PrinterStatus, StretchKind
from filamentry.printer.models import Attempt, Observation, Printer, Stretch
from filamentry.printer.observer import Observation as Watcher
from tests.test_printer_support import (
    START,
    Bench,
    Others,
    attempts_of,
    bench,
    look,
    others,
    picture,
    printer_settings,
    replay_requests,
)

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings", "replay_requests"]

type Row = tuple[str, int, int | None]


def _rows(factory: sessionmaker[Session], *kinds: StretchKind) -> list[Row]:
    """Kind, begin and end, in seconds since the start."""
    with factory() as session:
        found = session.scalars(select(Stretch).order_by(Stretch.began_at, Stretch.kind)).all()

    return [
        (row.kind, _seconds(row.began_at), None if row.ended_at is None else _seconds(row.ended_at))
        for row in found
        if not kinds or row.kind in kinds
    ]


def _seconds(moment: datetime) -> int:
    return round((moment - START).total_seconds())


def _clock(moment: str | None) -> str | None:
    return None if moment is None else moment[11:19]


def _timelines(client: TestClient) -> list[list[dict[str, Any]]]:
    """Of every print, the oldest first."""
    prints = client.get("/api/v1/printer/attempts").json()["items"]
    prints.sort(key=lambda one: one["started_at"])

    return [
        client.get(f"/api/v1/printer/attempts/{one['id']}/timeline").json()["items"]
        for one in prints
    ]


# --- The recording --------------------------------------------------------------------------------


def test_the_timeline_of_the_recording_is_the_same_after_playing_it_twice(
    client: TestClient,
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    for _ in range(2):
        watcher = Watcher()

        for _ in range(13):
            watcher.run(session_factory)

        label, clip = _timelines(client)
        # The label failed before 17:36, and nobody saw it: contact was lost at 17:31:30.
        assert {
            (row["kind"], _clock(row["began_at"]), _clock(row["ended_at"])) for row in label
        } == {
            ("camera_gap", "17:16:00", "17:26:00"),
            ("status_gap", "17:21:00", "17:31:00"),
            ("reading_change", "17:21:00", "17:31:00"),
            # Only the finish: it moved back when the nozzle was warm again.
            ("reading_change", "17:31:00", "17:31:00"),
            ("status_gap", "17:31:30", "17:36:00"),
            ("camera_gap", "17:31:30", "17:36:00"),
        }
        assert len(label) == 6
        drop = next(row for row in label if row["kind"] == "reading_change")
        assert drop["values"] == {
            "nozzle_before_c": "235",
            "nozzle_now_c": "205",
            "finish_before_at": "2026-01-15T18:01:00+00:00",
            "finish_now_at": "2026-01-15T18:16:00+00:00",
        }
        # Its steps lie 15 minutes apart, and nothing was missed in between.
        assert clip == []

        with session_factory.begin() as session:
            for printer in session.scalars(select(Printer)):
                printer.provider_state = {}


# --- Gaps -----------------------------------------------------------------------------------------


def test_a_lost_status_is_one_row_from_the_last_good_one_also_after_a_restart(
    bench: Bench, others: Others
) -> None:
    bench.see(look(0))
    bench.see(look(30, None))
    assert _rows(bench.factory) == []

    bench.see(look(31, None))
    bench.loop = Watcher()
    bench.see(httpx.ConnectError("no route"))
    bench.see(look(90, None))
    assert _rows(bench.factory, StretchKind.STATUS_GAP) == [("status_gap", 0, None)]

    bench.see(look(100))
    bench.see(look(110))
    assert _rows(bench.factory, StretchKind.STATUS_GAP) == [("status_gap", 0, 100)]


@pytest.mark.parametrize(("silence_s", "gaps"), [(30, []), (31, [("status_gap", 0, 31)])])
def test_a_gap_counts_from_thirty_seconds(
    bench: Bench, others: Others, silence_s: int, gaps: list[Row]
) -> None:
    bench.see(look(0))
    bench.see(look(silence_s))

    assert _rows(bench.factory, StretchKind.STATUS_GAP) == gaps


def test_the_camera_has_its_own_gap_of_more_than_a_minute_between_two_good_pictures(
    bench: Bench, others: Others
) -> None:
    bench.see(look(0), picture(0, "one"))
    bench.see(look(20), None)
    bench.see(look(40), None)
    bench.see(look(60), picture(60, "two"))
    assert _rows(bench.factory, StretchKind.CAMERA_GAP) == []

    for seconds in (80, 100, 121):
        bench.see(look(seconds), None)

    bench.see(look(130), picture(130, "three"))
    assert _rows(bench.factory, StretchKind.CAMERA_GAP) == [("camera_gap", 60, 130)]


def test_what_goes_on_after_the_print_is_cut_off_at_its_end(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0))
    bench.see(look(60, None))
    # The first report after the gap: it ended somewhere before this.
    bench.see(look(300, PrinterStatus.FINISHED, progress=100))
    [timeline] = _timelines(client)

    gap = next(row for row in timeline if row["kind"] == "status_gap")
    assert (_clock(gap["began_at"]), _clock(gap["ended_at"])) == ("17:00:00", "17:05:00")

    camera = next(row for row in timeline if row["kind"] == "camera_gap")
    assert _clock(camera["ended_at"]) == "17:05:00"


def test_stretches_stay_when_the_old_observations_go(
    bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FILAMENTRY_PRINTER_HISTORY_LIMIT", "2")
    monkeypatch.setenv("FILAMENTRY_PRINTER_HISTORY_S", "5")
    get_printer_settings.cache_clear()
    bench.see(look(0))

    for seconds in (60, 70, 80, 90):
        bench.see(look(seconds))

    with bench.factory() as session:
        assert len(session.scalars(select(Observation)).all()) == 2

    assert _rows(bench.factory, StretchKind.STATUS_GAP) == [("status_gap", 0, 60)]


# --- Pauses, errors and changes -------------------------------------------------------------------


def test_an_unknown_phase_does_not_end_a_pause(bench: Bench, others: Others) -> None:
    bench.see(look(0))
    bench.see(look(10, PrinterStatus.PAUSED))
    bench.see(look(20, PrinterStatus.UNKNOWN))
    bench.see(look(30, PrinterStatus.PAUSED))
    bench.see(look(40))

    assert _rows(bench.factory, StretchKind.PAUSED) == [("paused", 10, 40)]


def test_a_pause_at_the_printer_lasts_until_it_goes_on(bench: Bench, others: Others) -> None:
    bench.see(look(0))
    bench.see(look(10, PrinterStatus.PAUSED))
    bench.see(look(20, PrinterStatus.PAUSED))
    bench.see(look(30))

    assert _rows(bench.factory, StretchKind.PAUSED) == [("paused", 10, 30)]


def test_a_pause_that_ended_during_a_gap_lasts_only_as_long_as_it_was_seen(
    bench: Bench, others: Others
) -> None:
    bench.see(look(0, PrinterStatus.PAUSED))
    bench.see(look(20, PrinterStatus.PAUSED))
    bench.see(look(600))

    assert _rows(bench.factory, StretchKind.PAUSED) == [("paused", 0, 20)]


def test_a_pause_at_the_printer_is_not_stretched_over_a_time_nobody_looked(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0))
    bench.see(look(10, PrinterStatus.PAUSED))
    bench.see(look(20, PrinterStatus.PAUSED))
    [printer] = client.get("/api/v1/printer/printers").json()["items"]
    url = f"/api/v1/printer/printers/{printer['id']}/monitoring"
    client.put(url, json={"paused": True})
    client.put(url, json={"paused": False})
    bench.see(look(600))

    assert _rows(bench.factory, StretchKind.PAUSED) == [("paused", 10, 20)]


def test_an_error_code_stands_as_it_was_sent_until_the_printer_stops_sending_it(
    client: TestClient, bench: Bench, others: Others
) -> None:
    def with_code(seconds: int, code: str | None) -> PrinterObservation:
        return look(seconds).model_copy(update={"error_code": code})

    for seconds, code in ((0, None), (10, "0x5A-7"), (20, "0x5A-7"), (30, "12"), (40, None)):
        bench.see(with_code(seconds, code))

    [timeline] = _timelines(client)
    assert [
        (row["values"]["code"], _clock(row["began_at"]), _clock(row["ended_at"]))
        for row in timeline
        if row["kind"] == "error_code"
    ] == [("0x5A-7", "17:00:10", "17:00:30"), ("12", "17:00:30", "17:00:40")]


def test_a_drop_that_gets_deeper_is_one_change_until_the_nozzle_is_back(
    bench: Bench, others: Others
) -> None:
    for seconds, nozzle in ((0, 235), (10, 205), (20, 190), (30, 233)):
        bench.see(look(seconds, nozzle=nozzle))

    with bench.factory() as session:
        [change] = session.scalars(
            select(Stretch).where(Stretch.kind == StretchKind.READING_CHANGE)
        )

    assert change.values == {"nozzle_before_c": "235", "nozzle_now_c": "190"}
    assert (_seconds(change.began_at), _seconds(change.ended_at or START)) == (10, 30)


def test_a_drop_ends_when_the_nozzle_is_back_also_after_paused_monitoring(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0, nozzle=230))
    bench.see(look(20, nozzle=190))
    [printer] = client.get("/api/v1/printer/printers").json()["items"]
    url = f"/api/v1/printer/printers/{printer['id']}/monitoring"
    client.put(url, json={"paused": True})
    client.put(url, json={"paused": False})

    # Pausing closed the alert, but the nozzle is still cold.
    bench.see(look(600, nozzle=191))
    assert _rows(bench.factory, StretchKind.READING_CHANGE) == [("reading_change", 20, None)]

    for seconds in (610, 620):
        bench.see(look(seconds, nozzle=230))

    assert _rows(bench.factory, StretchKind.READING_CHANGE) == [("reading_change", 20, 610)]


# --- Nobody watching ------------------------------------------------------------------------------


def test_paused_monitoring_is_a_time_of_its_own_and_makes_no_second_print(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0))
    printer_id = client.get("/api/v1/printer/printers").json()["items"][0]["id"]
    url = f"/api/v1/printer/printers/{printer_id}/monitoring"
    bench.clock_ahead += timedelta(seconds=10)
    client.put(url, json={"paused": True})
    client.put(url, json={"paused": False})
    bench.see(look(600))
    bench.see(look(610))

    [row] = _rows(bench.factory, StretchKind.NOT_WATCHED, StretchKind.STATUS_GAP)
    assert (row[0], row[2]) == ("not_watched", 600)
    assert row[1] == pytest.approx(10, abs=5)

    with bench.factory() as session:
        [attempt] = session.scalars(select(Attempt))
        kinds = {one.kind for one in printer_service.stretches_of(session, attempt.id)}

    assert kinds == {StretchKind.NOT_WATCHED}


def test_a_time_without_filamentry_itself_is_not_a_lost_status(
    bench: Bench, others: Others
) -> None:
    bench.see(look(0))

    # The worker was off for an hour.
    with bench.factory.begin() as session:
        session.scalars(select(PrinterLook)).one().looked_at -= timedelta(hours=1)
        session.scalars(select(Printer)).one().watch_started_at = START - timedelta(hours=2)

    bench.see(look(3600))
    [row] = _rows(bench.factory)

    assert (row[0], row[2]) == ("not_watched", 3600)
    assert row[1] == pytest.approx(0, abs=5)


# --- Merged records -------------------------------------------------------------------------------


@pytest.fixture
def started_twice(client: TestClient, bench: Bench, others: Others) -> Attempt:
    """The printer started one print again after a gap, and the owner said that it is the same."""
    for seconds, progress in ((0, 50), (40, 60), (600, 4), (640, 9)):
        bench.see(look(seconds, job=None, progress=progress))

    first, second = attempts_of(bench.factory)
    assert second.possible_duplicate
    response = client.post(
        f"/api/v1/printer/attempts/{first.id}/merge",
        json={"version": first.version, "other_attempt_id": str(second.id)},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 200, response.text

    with bench.factory() as session:
        return session.get_one(Attempt, first.id)


def test_a_merged_print_has_both_timelines_in_order(
    client: TestClient, started_twice: Attempt
) -> None:
    timeline = client.get(f"/api/v1/printer/attempts/{started_twice.id}/timeline").json()
    gaps = [row for row in timeline["items"] if row["kind"] == "status_gap"]

    assert [(_clock(row["began_at"]), _clock(row["ended_at"])) for row in gaps] == [
        ("17:00:00", "17:00:40"),
        ("17:00:40", "17:10:00"),
        ("17:10:00", "17:10:40"),
    ]
    page = client.get(f"/api/v1/printer/attempts/{started_twice.id}/timeline?limit=1&offset=1")
    assert len(page.json()["items"]) == 1
    assert page.json()["total"] == timeline["total"]


def test_the_report_of_every_minute_asks_little_about_merged_records(
    bench: Bench, started_twice: Attempt
) -> None:
    """One question per print, whether other records were merged into it or not."""
    asked: list[str] = []

    def note(*arguments: Any) -> None:
        asked.append(arguments[2])

    with bench.factory() as session:
        merged = session.get_one(Attempt, started_twice.id)
        other = session.scalars(select(Attempt).where(Attempt.id != merged.id)).one()
        event.listen(session.get_bind(), "before_cursor_execute", note)

        try:
            assert _reported(session, other) == ([], ())
            assert len(asked) == 1
            # The printer started it again, so the other record is a later part.
            assert _reported(session, merged) == ([other.id], (other.id,))
        finally:
            event.remove(session.get_bind(), "before_cursor_execute", note)

    assert len(asked) == 2


def _reported(session: Session, attempt: Attempt) -> tuple[list[UUID], tuple[UUID, ...]]:
    """The merged records of the print, and those that are only a later part of it."""
    records = merged_records.merged_into(session, attempt.id)

    return [one.id for one in records], merged_records.later_part_ids(attempt, records)
