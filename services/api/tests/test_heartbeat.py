import os
from pathlib import Path

import pytest

from filamentry import heartbeat


def test_a_silent_part_is_noticed_beside_a_busy_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(heartbeat, "FOLDER", tmp_path / "beats")
    heartbeat.reset()
    heartbeat.beat("jobs-default", 60)
    heartbeat.beat("loop-printer", 60)
    os.utime(heartbeat.FOLDER / "loop-printer", (0, 0))

    assert heartbeat.silent_parts() == ["loop-printer"]
