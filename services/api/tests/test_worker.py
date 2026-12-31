import threading
from typing import cast
from unittest.mock import MagicMock

import pytest
from sqlalchemy import Connection
from sqlalchemy.orm import Session, sessionmaker

from filamentry import heartbeat, worker
from filamentry.core.jobs import LoopTask


def test_a_loop_that_keeps_failing_is_alive(monkeypatch: pytest.MonkeyPatch) -> None:
    """A switched-off printer fails every round; that must never restart the worker."""
    beats: list[str] = []
    rounds: list[int] = []
    stopping = threading.Event()
    monkeypatch.setattr(heartbeat, "beat", lambda name, _: beats.append(name))

    def printer_is_off(_: sessionmaker[Session]) -> None:
        rounds.append(1)
        if len(rounds) == 3:
            stopping.set()
        raise ConnectionError("switched off")

    task = LoopTask("printer", interval_s=0, run=printer_is_off)
    worker._repeat_while_locked(MagicMock(), task, stopping, cast(Connection, MagicMock()))

    assert beats == ["loop-printer"] * 3
