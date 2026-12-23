"""The reader of untrusted files must not reach the secrets of the processes around it.

A stand-in worker starts the real reader with a made-up marker in its environment, next to a
second process that has it too (the container's health check is such a neighbour). The reader
runs a probe instead of a parser and says whose environment it could read. Only these made-up
environments are ever looked at.
"""

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import filamentry
from filamentry.imports.parsing import isolation, reader

MARKER = "FILAMENTRY_SYNTHETIC_SECRET=synthetic-marker"

PROBE = """
import os
from pathlib import Path
from types import SimpleNamespace

from filamentry.imports.parsing import child
from filamentry.imports.parsing.types import ParseRefused


def probe(job):
    neighbours = {"worker": os.getppid(), "neighbour": int(job["original_name"])}
    readable = []

    for name, pid in neighbours.items():
        try:
            if b"MARKER" in Path(f"/proc/{pid}/environ").read_bytes():
                readable.append(name)
        except PermissionError:
            pass

    raise ParseRefused("probe", ",".join(readable) or "nothing")


child.run(probe)
"""

WORKER = """
import sys
from pathlib import Path
from types import SimpleNamespace

from filamentry.imports.parsing import reader
from filamentry.imports.parsing.types import ParseRefused

probe, neighbour, output = sys.argv[1:]
reader._child_command = lambda: [sys.executable, "-P", probe]

try:
    reader.read_file(Path(probe), neighbour, Path(output))
except ParseRefused as refused:
    print(refused.code, refused.message)
"""


def test_the_reader_cannot_read_the_environment_of_other_processes(tmp_path: Path) -> None:
    probe = tmp_path / "probe.py"
    probe.write_text(PROBE.replace("MARKER", MARKER))
    name, value = MARKER.split("=")
    environment = {"PYTHONPATH": str(Path(filamentry.__file__).parents[1]), name: value}
    neighbour = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"], env=environment
    )

    try:
        worker = subprocess.run(  # noqa: S603 - fixed script, synthetic values
            [sys.executable, "-c", WORKER, str(probe), str(neighbour.pid), str(tmp_path / "out")],
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
    finally:
        neighbour.kill()
        neighbour.wait()

    assert worker.stdout.strip() == "probe nothing"


def test_a_host_without_landlock_is_logged_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(isolation, "landlock_is_available", lambda: False)
    reader._warn_once_without_sandbox.cache_clear()

    reader._warn_once_without_sandbox()
    reader._warn_once_without_sandbox()
    reader._warn_once_without_sandbox.cache_clear()

    assert [record.levelname for record in caplog.records] == ["WARNING"]


def test_a_protection_that_fails_is_not_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    refusing = SimpleNamespace(prctl=lambda *_: -1)
    monkeypatch.setattr(isolation, "_libc", lambda: refusing)

    with pytest.raises(OSError, match="PR_SET_DUMPABLE"):
        isolation.hide_this_process()
