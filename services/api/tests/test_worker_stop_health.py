"""The worker's health check within the time that Compose gives it."""

import socket
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from filamentry import heartbeat
from filamentry.core.settings import get_settings

COMPOSE_TIMEOUT_S = 5


@pytest.fixture
def silent_port() -> Iterator[int]:
    """Takes connections and never says a word, like a database that hangs."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        yield server.getsockname()[1]


def test_a_database_that_hangs_is_reported_in_time(
    silent_port: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(heartbeat, "FOLDER", tmp_path / "beats")
    monkeypatch.setenv(
        "FILAMENTRY_DATABASE_URL", f"postgresql+psycopg://test@127.0.0.1:{silent_port}/test"
    )
    get_settings.cache_clear()
    heartbeat.reset()
    heartbeat.beat("jobs-default", 60)
    started = time.monotonic()

    with pytest.raises(SystemExit) as unhealthy:
        heartbeat.main()

    assert "database" in str(unhealthy.value.code)
    assert time.monotonic() - started < COMPOSE_TIMEOUT_S
