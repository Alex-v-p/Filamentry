"""Whether every part works (docs/design/D9.md, "Health"). Codes, counts and times only."""

import logging
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as NoAnswerInTime
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from importlib.metadata import version

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import service as ai
from filamentry.ai.contracts import AiState
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Job, JobStatus
from filamentry.library import storage as library_files
from filamentry.printer import service as printer
from filamentry.printer.contracts import SourceKind
from filamentry.storage import borrowed
from filamentry.storage.contracts import SignOfLife, WaitingWork
from filamentry.storage.models import SINGLE_ROW, StorageWatch, WorkerPart

logger = logging.getLogger(__name__)

# The worker reports four times in this time, so a restart of a few seconds isn't "stopped".
WORKER_GONE_AFTER = timedelta(seconds=60)
# "Check now" is busy at most this long.
CHECK_TIMEOUT_S = 15

# What stands still with a part of the worker, by the start of its name. The order counts: the
# first one that fits. A part without any does housekeeping that nobody notices missing at once.
_WORK_OF_PARTS: tuple[tuple[str, tuple[WaitingWork, ...]], ...] = (
    ("loop-printer-observe", (WaitingWork.PRINTER,)),
    ("jobs-parsing", (WaitingWork.FILES,)),
    ("loop-imports.", (WaitingWork.FILES,)),
    ("jobs-background", (WaitingWork.FILES, WaitingWork.AI)),
    ("jobs-ask", (WaitingWork.AI,)),
    ("jobs-detection", (WaitingWork.AI,)),
    ("loop-ai.", (WaitingWork.AI,)),
)

_WAITING_KINDS = ("imports.parse", "imports.pictures", "ai.%")

_LOST_AI = {AiState.UNREACHABLE, AiState.REFUSED, AiState.NOT_CONFIGURED}


class WorkerState(StrEnum):
    WORKING = "working"
    STOPPED = "stopped"
    # The worker never reported: this is the first minute, or it never started.
    UNKNOWN = "unknown"


class LinkState(StrEnum):
    """The printer connection and the AI."""

    WORKING = "working"
    # Nothing heard yet.
    UNKNOWN = "unknown"
    LOST = "lost"
    NO_FREE_CONNECTION = "no_free_connection"
    PAUSED = "paused"
    OFF = "off"
    # "Check now" waited for it as long as it may.
    NO_ANSWER = "no_answer"


@dataclass(frozen=True)
class WorkerHealth:
    state: WorkerState
    # The last sign of life of the part that stopped first.
    stopped_at: datetime | None
    not_done: tuple[WaitingWork, ...]
    waiting_jobs: int


@dataclass(frozen=True)
class OfflineFolder:
    name: str
    since: datetime | None


@dataclass(frozen=True)
class LinkHealth:
    state: LinkState
    # Since when it is lost, as far as that is known.
    since: datetime | None = None
    # Monitoring goes on by itself at this time. None: until the owner turns it on.
    paused_until: datetime | None = None


@dataclass(frozen=True)
class Health:
    checked_at: datetime
    version: str
    worker: WorkerHealth
    offline_folders: tuple[OfflineFolder, ...]
    printer: LinkHealth
    ai: LinkHealth
    # Whether every row is green or grey: "Everything works."
    is_all_well: bool


def health(session: Session, *, ai_gave_no_answer: bool = False) -> Health:
    printer_row = _printer(session)
    ai_row = LinkHealth(LinkState.NO_ANSWER) if ai_gave_no_answer else _ai(session)
    worker = _worker(session, printer_row, ai_row)
    folders = tuple(OfflineFolder(name, since) for name, since in borrowed.offline_folders(session))
    fine = {LinkState.WORKING, LinkState.PAUSED, LinkState.OFF}

    return Health(
        checked_at=utc_now(),
        version=version("filamentry"),
        worker=worker,
        offline_folders=folders,
        printer=printer_row,
        ai=ai_row,
        is_all_well=(
            worker.state is WorkerState.WORKING
            and not folders
            and printer_row.state in fine
            and ai_row.state in fine
        ),
    )


# --- The rows -------------------------------------------------------------------------------------


def _worker(session: Session, printer_row: LinkHealth, ai_row: LinkHealth) -> WorkerHealth:
    parts = session.scalars(
        select(WorkerPart).order_by(WorkerPart.name).execution_options(populate_existing=True)
    ).all()
    waiting_jobs = _count_waiting_jobs(session)

    if not parts:
        return WorkerHealth(WorkerState.UNKNOWN, None, (), waiting_jobs)

    now = utc_now()
    stopped = {part.name: at for part in parts if (at := _stopped_at(part, now)) is not None}

    if not stopped:
        return WorkerHealth(WorkerState.WORKING, None, (), waiting_jobs)

    # Something that is off by choice doesn't wait for anything.
    off = {
        work
        for work, row in ((WaitingWork.PRINTER, printer_row), (WaitingWork.AI, ai_row))
        if row.state is LinkState.OFF
    }
    not_done = {work for name in stopped for work in _work_of(name)} - off

    return WorkerHealth(
        WorkerState.STOPPED,
        min(stopped.values()),
        tuple(work for work in WaitingWork if work in not_done),
        waiting_jobs,
    )


def _stopped_at(part: WorkerPart, now: datetime) -> datetime | None:
    if now - part.reported_at > WORKER_GONE_AFTER:
        return part.reported_at

    if now - part.last_sign_at > timedelta(seconds=part.max_silence_s):
        return part.last_sign_at

    return None


def _work_of(part_name: str) -> tuple[WaitingWork, ...]:
    return next(
        (work for start, work in _WORK_OF_PARTS if part_name.startswith(start)),
        (),
    )


def _count_waiting_jobs(session: Session) -> int:
    """Files, previews and AI; the housekeeping of the app itself is nobody's concern."""
    return session.execute(
        select(func.count())
        .select_from(Job)
        .where(
            Job.status == JobStatus.QUEUED,
            Job.kind.like(func.any(list(_WAITING_KINDS))),
        )
    ).scalar_one()


def _printer(session: Session) -> LinkHealth:
    kind = printer.source_state(session).kind

    if kind is SourceKind.OFF:
        return LinkHealth(LinkState.OFF)

    link = borrowed.printer_link(session)

    if link is None:
        return LinkHealth(LinkState.UNKNOWN)

    if link.is_paused:
        return LinkHealth(LinkState.PAUSED, paused_until=link.paused_until)

    # What the recording plays is no problem of this server.
    if kind is SourceKind.DEMO or link.has_fresh_status:
        return LinkHealth(LinkState.WORKING)

    if link.has_no_free_connection:
        return LinkHealth(LinkState.NO_FREE_CONNECTION, since=link.last_status_at)

    if link.last_status_at is None:
        return LinkHealth(LinkState.UNKNOWN)

    return LinkHealth(LinkState.LOST, since=link.last_status_at)


def _ai(session: Session) -> LinkHealth:
    state = ai.status(session).state

    if state is AiState.SWITCHED_OFF:
        return LinkHealth(LinkState.OFF)

    if state in _LOST_AI:
        watch = session.get(StorageWatch, SINGLE_ROW)

        return LinkHealth(LinkState.LOST, since=watch.ai_lost_at if watch else None)

    return LinkHealth(LinkState.WORKING if state is AiState.READY else LinkState.UNKNOWN)


# --- Written by the worker ------------------------------------------------------------------------


def report_parts(factory: sessionmaker[Session], signs: list[SignOfLife]) -> None:
    """The present parts of the worker, in place of the ones that a former version had."""
    if not signs:
        return

    now = utc_now()

    with unit_of_work(factory) as session:
        for sign in signs:
            values = {
                "last_sign_at": sign.last_sign_at,
                "max_silence_s": sign.max_silence_s,
                "reported_at": now,
            }
            session.execute(
                insert(WorkerPart)
                .values(name=sign.name, **values)
                .on_conflict_do_update(index_elements=[WorkerPart.name], set_=values)
            )

        session.execute(
            delete(WorkerPart).where(WorkerPart.name.not_in([sign.name for sign in signs]))
        )


def watch(factory: sessionmaker[Session]) -> None:
    """Remembers since when the files or the AI are out of reach."""
    now = utc_now()

    with unit_of_work(factory) as session:
        files_lost_at = None if are_files_there(session) else now
        ai_lost_at = now if ai.status(session).state in _LOST_AI else None
        found = {"files_lost_at": files_lost_at, "ai_lost_at": ai_lost_at}
        session.execute(
            insert(StorageWatch).values(id=SINGLE_ROW, **found).on_conflict_do_nothing()
        )
        row = session.get_one(
            StorageWatch, SINGLE_ROW, with_for_update=True, populate_existing=True
        )

        # The first moment counts, until it is back.
        row.files_lost_at = (row.files_lost_at or files_lost_at) if files_lost_at else None
        row.ai_lost_at = (row.ai_lost_at or ai_lost_at) if ai_lost_at else None


def are_files_there(session: Session) -> bool:
    """Whether the originals can be reached. An empty folder is a share that isn't connected,
    unless the library has no files."""
    if not library_files.can_reach_originals():
        return False

    return not library_files.holds_no_originals() or borrowed.count_originals(session) == 0


# --- Check now ------------------------------------------------------------------------------------


def check_now() -> bool:
    """Asks again what can be asked. False when the AI gave no answer in time.

    The printer is never asked here: the worker's own next look comes sooner.
    """
    with unit_of_work() as session:
        borrowed.look_at_printer_now(session)
        borrowed.scan_folders_now(session)

    # Not in a ``with``: that would wait for the slow answer after all.
    asking = ThreadPoolExecutor(max_workers=1, thread_name_prefix="health-check")

    try:
        state, detail, _ = asking.submit(ai.check_health).result(timeout=CHECK_TIMEOUT_S)
    except NoAnswerInTime:
        return False
    finally:
        asking.shutdown(wait=False)

    with unit_of_work() as session:
        ai.store_health(session, state, detail)

    return True
