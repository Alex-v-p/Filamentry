"""A status that gets lost while nobody looks at the page: one gap and one alert, with the real
waits between two tries (D6, "Connection details"; D7, "Printer status interrupted")."""

from collections.abc import Callable
from datetime import datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from filamentry.alerts import sources
from filamentry.alerts.contracts import AlertCategory
from filamentry.printer import alerting, ingest, observer, signals
from filamentry.printer.contracts import (
    CameraFrame,
    ConnectionProblem,
    PrinterObservation,
    PrinterStatus,
    StretchKind,
)
from filamentry.printer.models import Printer, Stretch
from tests.test_printer_support import (
    START,
    Bench,
    Others,
    bench,
    incidents_of,
    look,
    others,
    picture,
    printer_settings,
)

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings"]

STATUS = AlertCategory.TELEMETRY_INTERRUPTED
ROUND_S = 2
TIMEOUT_S = 5


class Clock:
    """The server's clock for the whole loop, in seconds since the start."""

    def __init__(self) -> None:
        self.seconds = 0

    def __call__(self) -> datetime:
        return START + timedelta(seconds=self.seconds)


@pytest.fixture
def clock(bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch) -> Clock:
    made = Clock()

    for module in (observer, ingest, alerting, signals, sources):
        monkeypatch.setattr(module, "utc_now", made)

    return made


type Answer = Callable[[], PrinterObservation]


def _answers(
    bench: Bench,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
    answer: Answer,
    *,
    has_picture: bool = False,
) -> None:
    """What the printer and its camera say from now on."""

    def fetch() -> CameraFrame:
        if not has_picture:
            raise httpx.ConnectError("synthetic")

        return picture(clock.seconds, f"picture {clock.seconds}")

    monkeypatch.setattr(bench.printer, "observe", answer)
    monkeypatch.setattr(bench.printer, "fetch_frame", fetch)


def _says(clock: Clock, status: PrinterStatus) -> Answer:
    return lambda: look(clock.seconds, status)


def _no_free_connection(clock: Clock) -> Answer:
    problem = {"problem": ConnectionProblem.NO_FREE_CONNECTION}

    return lambda: look(clock.seconds, None).model_copy(update=problem)


def _times_out(clock: Clock) -> Answer:
    def answer() -> PrinterObservation:
        clock.seconds += TIMEOUT_S
        raise httpx.ReadTimeout("synthetic")

    return answer


def _watch(bench: Bench, clock: Clock, seconds: int) -> None:
    """The rounds of the worker, with every wait as the app chose it."""
    until = clock.seconds + seconds

    while clock.seconds < until:
        bench.loop.run(bench.factory)
        clock.seconds += ROUND_S


def _stretches(bench: Bench) -> list[tuple[str, int, int | None]]:
    """Those of the status and of the watching: kind, begin and end."""
    kinds = (StretchKind.STATUS_GAP, StretchKind.NOT_WATCHED)

    with bench.factory() as session:
        rows = session.scalars(
            select(Stretch).where(Stretch.kind.in_(kinds)).order_by(Stretch.began_at)
        ).all()

    return [
        (
            row.kind,
            round((row.began_at - START).total_seconds()),
            None if row.ended_at is None else round((row.ended_at - START).total_seconds()),
        )
        for row in rows
    ]


@pytest.mark.parametrize("status", [PrinterStatus.IDLE, PrinterStatus.PRINTING])
@pytest.mark.parametrize("lost", [_no_free_connection, _times_out])
def test_a_status_lost_while_nobody_looks_is_one_gap_and_one_alert(
    bench: Bench,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
    lost: Callable[[Clock], Answer],
    status: PrinterStatus,
) -> None:
    _answers(bench, clock, monkeypatch, _says(clock, status), has_picture=True)
    _watch(bench, clock, 10)
    last_good_s = clock.seconds - ROUND_S

    _answers(bench, clock, monkeypatch, lost(clock))
    _watch(bench, clock, 100)
    assert incidents_of(bench.factory, STATUS) == []

    # After two minutes, at the first try that comes then.
    _watch(bench, clock, 60)
    [alert] = incidents_of(bench.factory, STATUS)
    assert alert.started_at == START + timedelta(seconds=last_good_s)

    _watch(bench, clock, 500)
    assert _stretches(bench) == [("status_gap", last_good_s, None)]
    assert len(incidents_of(bench.factory, STATUS)) == 1


def test_a_viewer_who_leaves_during_the_wait_does_not_cut_the_gap(
    bench: Bench, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    _answers(bench, clock, monkeypatch, _says(clock, PrinterStatus.IDLE), has_picture=True)
    _watch(bench, clock, 10)
    last_good_s = clock.seconds - ROUND_S

    with bench.factory.begin() as session:
        session.scalars(select(Printer)).one().picture_wanted_at = clock()

    _answers(bench, clock, monkeypatch, _no_free_connection(clock))
    _watch(bench, clock, 300)

    assert _stretches(bench) == [("status_gap", last_good_s, None)]


def test_a_stop_of_filamentry_during_a_long_wait_is_a_time_nobody_watched(
    bench: Bench, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    _answers(bench, clock, monkeypatch, _says(clock, PrinterStatus.IDLE), has_picture=True)
    _watch(bench, clock, 10)
    _answers(bench, clock, monkeypatch, _no_free_connection(clock))
    # Tries after 0 and 120 s, so the next one is planned 420 s after the first.
    _watch(bench, clock, 140)
    stopped_s = clock.seconds
    clock.seconds += 200
    back_s = clock.seconds
    _watch(bench, clock, 10)

    assert _stretches(bench) == [
        ("status_gap", 8, stopped_s),
        ("not_watched", stopped_s, back_s),
    ]
