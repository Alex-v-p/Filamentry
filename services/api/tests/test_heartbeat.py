import os
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry import heartbeat
from filamentry.core.settings import get_settings


def test_a_silent_part_is_noticed_beside_a_busy_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(heartbeat, "FOLDER", tmp_path / "beats")
    heartbeat.reset()
    heartbeat.beat("jobs-default", 60)
    heartbeat.beat("loop-printer", 60)
    os.utime(heartbeat.FOLDER / "loop-printer", (0, 0))

    assert heartbeat.silent_parts() == ["loop-printer"]


@pytest.fixture
def busy_worker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(heartbeat, "FOLDER", tmp_path / "beats")
    heartbeat.reset()
    heartbeat.beat("jobs-default", 60)


def test_a_worker_without_a_database_is_not_healthy(
    busy_worker: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Nothing listens on port 1.
    monkeypatch.setenv("FILAMENTRY_DATABASE_URL", "postgresql+psycopg://test@127.0.0.1:1/test")
    get_settings.cache_clear()

    with pytest.raises(SystemExit) as unhealthy:
        heartbeat.main()

    assert "database" in str(unhealthy.value.code)


@pytest.mark.postgres
def test_a_worker_with_a_database_is_healthy(
    busy_worker: None, session_factory: sessionmaker[Session]
) -> None:
    heartbeat.main()
