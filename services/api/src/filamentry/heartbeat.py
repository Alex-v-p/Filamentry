"""Worker health: ``python -m filamentry.heartbeat`` fails when any part of the worker is stuck, or
when the worker cannot reach the database.

Each job lane and loop has its own file, touched after a successful round and holding the number
of seconds it may stay silent. One busy part therefore never hides another that hangs. A part also
gives a sign of life while the database is away, because restarting the worker would not help then;
so the database is asked separately. For the storage page the worker copies these signs to the
database (``worker._report_life``). The container runs this every few seconds: keep it light.
"""

import shutil
import sys
import time
from pathlib import Path

import psycopg

from filamentry.core.settings import get_settings

FOLDER = Path("/tmp/filamentry-worker")  # noqa: S108 - private to the container

# Compose gives the whole check 5 s. A name lookup that takes longer, because the database container
# is gone, runs into that limit, which counts as unhealthy as well.
CONNECT_TIMEOUT_S = 2


def reset() -> None:
    shutil.rmtree(FOLDER, ignore_errors=True)
    FOLDER.mkdir()


def beat(name: str, max_silence_s: float) -> None:
    (FOLDER / name).write_text(str(max_silence_s))


def signs_of_life() -> list[tuple[str, float, float]]:
    """Every part with its last sign (seconds since 1970) and how long it may stay silent."""
    signs = []

    for path in sorted(FOLDER.iterdir()):
        max_silence_s = path.read_text()

        # Empty for a moment while it is being written; the next round has it.
        if max_silence_s:
            signs.append((path.name, path.stat().st_mtime, float(max_silence_s)))

    return signs


def silent_parts() -> list[str]:
    now = time.time()

    return sorted(
        path.name
        for path in FOLDER.iterdir()
        if now - path.stat().st_mtime > float(path.read_text() or "inf")
    )


def database_answers() -> bool:
    """A connection of its own, without SQLAlchemy, which takes long to load."""
    url = get_settings().database_url.get_secret_value().replace("+psycopg", "", 1)

    try:
        psycopg.connect(url, connect_timeout=CONNECT_TIMEOUT_S).close()
    except psycopg.OperationalError:
        return False

    return True


def main() -> None:
    if not FOLDER.exists():
        sys.exit("The worker has not started.")

    if silent := silent_parts():
        sys.exit(f"No sign of life from: {', '.join(silent)}")

    if not database_answers():
        sys.exit("The worker cannot reach the database.")


if __name__ == "__main__":
    main()
