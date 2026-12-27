"""What the demo module knows, for modules that may not call it.

``alerts``, ``printer`` and ``ai`` ask ``demo_now()``. The demo module connects itself when the
application starts. It only reads and takes no lock.
"""

from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import func, select
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class DemoNow:
    # Only then may the recorded printer be watched. Otherwise it would bring demo prints into a
    # library that started empty, or whose demo data was removed.
    is_loaded: bool


def _recording_lock() -> Any:
    return func.hashtextextended("demo.recording", 0)


def hold_recording(session: Session) -> None:
    """For the worker, before it reads whether it may play the recording."""
    session.execute(select(func.pg_advisory_xact_lock_shared(_recording_lock())))


def stop_recording(session: Session) -> None:
    """For the removal of the demo data: waits for a round of the worker, and keeps out the next."""
    session.execute(select(func.pg_advisory_xact_lock(_recording_lock())))


class DemoPort(Protocol):
    def now(self, session: Session) -> DemoNow: ...


_connected: list[DemoPort] = []


def connect(port: DemoPort) -> None:
    _connected[:] = [port]


def demo_now(session: Session) -> DemoNow:
    """No installation setting has a say in this: only loading and removing change it (D9)."""
    return _connected[0].now(session) if _connected else DemoNow(is_loaded=False)
