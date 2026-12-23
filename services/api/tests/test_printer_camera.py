"""The camera relay: allowed pictures only, never a frozen or old one shown as live (H49)."""

from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.settings import get_settings
from filamentry.printer import service
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import CameraFrame
from filamentry.printer.models import Printer
from tests.test_printer_support import (
    Bench,
    Others,
    bench,
    look,
    others,
    picture,
    printer_settings,
)

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings"]

SVG = "image/svg+xml"


def _printer(client: TestClient) -> dict[str, Any]:
    printer: dict[str, Any] = client.get("/api/v1/printer/printers").json()["items"][0]

    return printer


def _frame_url(client: TestClient) -> str:
    return f"/api/v1/printer/printers/{_printer(client)['id']}/camera/frame"


def _svg(seconds: int) -> CameraFrame:
    original = picture(seconds, "svg", media_type=SVG)

    return CameraFrame(
        received_at=original.received_at,
        device_time=None,
        media_type=SVG,
        data=b"<svg xmlns='http://www.w3.org/2000/svg'/>",
        frame_key="svg",
        simulated=True,
    )


def _kept(factory: sessionmaker[Session]) -> list[CameraFrame]:
    with factory() as session:
        printer_id = session.scalars(select(Printer.id)).one()

        return service.recent_frames(session, printer_id)


def test_the_frame_is_served_uncached_with_its_receipt_time(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0), picture(0, "one"))

    response = client.get(_frame_url(client))

    assert response.content == picture(0, "one").data
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-received-at"] == picture(0, "one").received_at.isoformat()


def test_an_svg_is_served_only_from_a_simulated_printer_and_sandboxed(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0), _svg(0))
    assert client.get(_frame_url(client)).json()["code"] == "camera_unavailable"
    assert _kept(bench.factory) == []

    bench.printer.simulated = True
    bench.see(look(10), _svg(10))
    response = client.get(_frame_url(client))

    assert response.headers["content-type"] == SVG
    assert response.headers["content-security-policy"].startswith("sandbox")


@pytest.mark.parametrize("media_type", ["text/html", "image/jpeg"])
def test_a_picture_of_another_type_is_refused(
    bench: Bench, others: Others, media_type: str
) -> None:
    bench.see(look(0), picture(0, "not that", media_type=media_type))

    assert _kept(bench.factory) == []


def test_a_frozen_feed_is_not_shown_as_live(
    client: TestClient, bench: Bench, others: Others
) -> None:
    for seconds in (0, 15, 30):
        bench.see(look(seconds), picture(seconds, "same"))

    camera = _printer(client)["camera"]

    assert (camera["frozen"], camera["state"]) == (True, "stale")
    assert [frame.received_at for frame in _kept(bench.factory)] == [
        picture(30, "same").received_at
    ]


def test_an_old_picture_turns_stale_then_unavailable(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0), picture(0, "one"))
    states = []

    for silence_s in (20, 60):
        with bench.factory.begin() as session:
            printer = session.scalars(select(Printer)).one()
            assert printer.clock_wall_at is not None
            printer.clock_wall_at -= timedelta(seconds=silence_s)

        states.append(_printer(client)["camera"]["state"])

    assert states == ["stale", "unavailable"]
    assert client.get(_frame_url(client)).status_code == 503


def test_the_evidence_buffer_is_short_and_survives_a_cleared_cache(
    bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FILAMENTRY_PRINTER_EVIDENCE_FRAMES", "3")
    get_printer_settings.cache_clear()

    for number in range(6):
        bench.see(look(number), picture(number, f"frame {number}"))

    files = list(get_settings().cache_dir.rglob("*"))
    assert len([path for path in files if path.is_file()]) == 3
    assert [frame.frame_key for frame in _kept(bench.factory)] == [
        "frame 3",
        "frame 4",
        "frame 5",
    ]

    for path in files:
        if path.is_file():
            path.unlink()

    bench.see(look(10), picture(10, "frame 5"))

    assert [frame.frame_key for frame in _kept(bench.factory)] == ["frame 5"]
