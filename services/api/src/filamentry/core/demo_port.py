"""What the demo module knows, for modules that may not call it.

``alerts``, ``printer`` and ``ai`` ask ``demo_now()``. The demo module connects itself when the
application starts. It only reads and takes no lock.
"""

from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.core.settings import get_settings


@dataclass(frozen=True)
class DemoNow:
    is_loaded: bool
    # Whether the recorded printer may be watched. Not after the demo data was removed: it would
    # bring new demo prints into the owner's own library.
    may_play_recording: bool


def _recording_lock() -> Any:
    return func.hashtextextended("demo.recording", 0)


def hold_recording(session: Session) -> None:
    """For the worker, before it reads whether it may play the recording."""
    session.execute(select(func.pg_advisory_xact_lock_shared(_recording_lock())))


def stop_recording(session: Session) -> None:
    """For the removal of the demo data: waits for a round of the worker, and keeps out the next."""
    session.execute(select(func.pg_advisory_xact_lock(_recording_lock())))


class DemoPort(Protocol):
    def now(self, session: Session) -> DemoNow | None:
        """None: the demo data was never loaded or removed here."""
        ...


_connected: list[DemoPort] = []


def connect(port: DemoPort) -> None:
    _connected[:] = [port]


def demo_now(session: Session) -> DemoNow:
    known = _connected[0].now(session) if _connected else None

    if known is not None:
        return known

    # ASSUMPTION(demo-loaded): before the first load the installation setting that marks an
    # installation as demo data still says so, for the development stacks that set it.
    return DemoNow(is_loaded=get_settings().demo, may_play_recording=True)
