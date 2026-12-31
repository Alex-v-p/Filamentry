"""The health of the parts (C33)."""

import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from filamentry import heartbeat, worker
from filamentry.ai import service as ai
from filamentry.ai.contracts import AiState
from filamentry.core.clock import utc_now
from filamentry.core.jobs import enqueue
from filamentry.core.settings import get_settings
from filamentry.modules import build_job_registry
from filamentry.storage import health, service
from filamentry.storage.contracts import SignOfLife
from filamentry.storage.models import WorkerPart
from tests.demo_loaded import demo_counts_as_loaded
from tests.test_storage_support import Factory

HEALTH = "/api/v1/storage/health"
PARTS = ("jobs-parsing", "jobs-ask", "loop-printer-observe", "loop-storage.count")


def _report(factory: Factory, **silent_for_s: float) -> None:
    """All parts just gave a sign, except these (``_`` for ``-``)."""
    now = utc_now()
    signs = [
        SignOfLife(name, now - timedelta(seconds=silent_for_s.get(name.replace("-", "_"), 0)), 60)
        for name in PARTS
    ]
    service.report_parts(factory, signs)


@pytest.fixture
def with_printer_and_ai(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FILAMENTRY_REPLAY_URL", "http://replay.invalid")
    demo_counts_as_loaded(monkeypatch)
    monkeypatch.setenv("FILAMENTRY_AI_PROVIDER", "fake")
    get_settings.cache_clear()


@pytest.mark.postgres
def test_only_the_part_that_stopped_is_named(
    client: TestClient, session_factory: Factory, with_printer_and_ai: None
) -> None:
    _report(session_factory)
    assert client.get(HEALTH).json()["worker"]["state"] == "working"

    _report(session_factory, loop_printer_observe=90)
    stopped = client.get(HEALTH).json()

    assert stopped["worker"]["state"] == "stopped"
    assert stopped["worker"]["not_done"] == ["printer"]
    assert stopped["is_all_well"] is False
    since = datetime.fromisoformat(stopped["worker"]["stopped_at"])
    assert timedelta(seconds=85) < utc_now() - since < timedelta(seconds=150)


@pytest.mark.postgres
def test_a_worker_that_is_gone_stops_everything_that_is_on(
    client: TestClient, session_factory: Factory, with_printer_and_ai: None
) -> None:
    _report(session_factory)

    with session_factory() as session, session.begin():
        session.execute(update(WorkerPart).values(reported_at=utc_now() - timedelta(minutes=5)))

    assert client.get(HEALTH).json()["worker"]["not_done"] == ["printer", "files", "ai"]


@pytest.mark.postgres
def test_what_is_off_by_choice_is_no_problem(client: TestClient, session_factory: Factory) -> None:
    _report(session_factory)
    working = client.get(HEALTH).json()
    assert (working["printer"]["state"], working["ai"]["state"]) == ("off", "off")
    assert working["is_all_well"] is True

    _report(session_factory, loop_printer_observe=90, jobs_ask=90)
    assert client.get(HEALTH).json()["worker"]["not_done"] == []


@pytest.mark.postgres
def test_a_worker_that_never_reported_is_unknown(client: TestClient) -> None:
    answer = client.get(HEALTH).json()

    assert (answer["worker"]["state"], answer["is_all_well"]) == ("unknown", False)


@pytest.mark.postgres
def test_files_previews_and_ai_count_as_waiting(
    client: TestClient, session_factory: Factory
) -> None:
    with session_factory() as session, session.begin():
        for kind in ("imports.parse", "imports.pictures", "ai.ask", "library.remove_original"):
            enqueue(session, kind, {})

    assert client.get(HEALTH).json()["worker"]["waiting_jobs"] == 3


@pytest.mark.postgres
def test_an_ai_that_is_lost_keeps_its_first_moment(
    client: TestClient, session_factory: Factory, with_printer_and_ai: None
) -> None:
    def note(state: AiState) -> str | None:
        with session_factory() as session, session.begin():
            ai.store_health(session, state, None)

        health.watch(session_factory)
        row = client.get(HEALTH).json()["ai"]
        assert row["state"] == ("lost" if state is AiState.UNREACHABLE else "working")

        return str(row["since"]) if row["since"] else None

    first = note(AiState.UNREACHABLE)

    assert first is not None
    assert note(AiState.UNREACHABLE) == first
    assert note(AiState.READY) is None


@pytest.mark.postgres
def test_check_now_stops_waiting_for_a_slow_ai(
    client: TestClient, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    _report(session_factory)
    monkeypatch.setattr(health, "CHECK_TIMEOUT_S", 0.05)
    monkeypatch.setattr(ai, "check_health", lambda: time.sleep(0.5))

    checked = client.post(f"{HEALTH}/check").json()

    assert checked["ai"]["state"] == "no_answer"
    assert checked["is_all_well"] is False


def test_the_worker_hands_over_every_sign_of_life(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(heartbeat, "FOLDER", tmp_path / "beats")
    heartbeat.reset()
    heartbeat.beat("jobs-default", 60)
    # Caught in the middle of being written.
    (heartbeat.FOLDER / "loop-half").write_text("")
    handed: list[SignOfLife] = []
    stopping = threading.Event()

    def report(_: object, signs: list[SignOfLife]) -> None:
        handed.extend(signs)
        stopping.set()

    monkeypatch.setattr(service, "report_parts", report)
    worker._report_life(None, stopping)  # type: ignore[arg-type]

    [sign] = handed
    assert (sign.name, sign.max_silence_s) == ("jobs-default", 60)
    assert datetime.now(UTC) - sign.last_sign_at < timedelta(minutes=1)


def test_every_part_with_a_known_name_still_exists() -> None:
    """A renamed loop would otherwise stop without anybody being told what waits."""
    registry = build_job_registry()
    parts = [f"loop-{task.name}" for task in registry.loops]
    parts += [f"jobs-{lane}" for lane in set(registry.lanes.values())]

    for start, _ in health._WORK_OF_PARTS:
        assert any(part.startswith(start) for part in parts), start
