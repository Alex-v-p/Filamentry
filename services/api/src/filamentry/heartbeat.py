"""Worker health: ``python -m filamentry.heartbeat`` fails when any part of the worker is stuck.

Each job lane and loop has its own file, touched after a successful round and holding the number
of seconds it may stay silent. One busy part therefore never hides another that hangs. Standard
library only, because the container runs this every few seconds.
"""

import shutil
import sys
import time
from pathlib import Path

FOLDER = Path("/tmp/filamentry-worker")  # noqa: S108 - private to the container


def reset() -> None:
    shutil.rmtree(FOLDER, ignore_errors=True)
    FOLDER.mkdir()


def beat(name: str, max_silence_s: float) -> None:
    (FOLDER / name).write_text(str(max_silence_s))


def silent_parts() -> list[str]:
    now = time.time()

    return sorted(
        path.name
        for path in FOLDER.iterdir()
        if now - path.stat().st_mtime > float(path.read_text() or "inf")
    )


def main() -> None:
    if not FOLDER.exists():
        sys.exit("The worker has not started.")

    if silent := silent_parts():
        sys.exit(f"No sign of life from: {', '.join(silent)}")


if __name__ == "__main__":
    main()
