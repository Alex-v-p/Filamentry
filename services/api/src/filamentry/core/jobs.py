"""A PostgreSQL-backed job queue for slow or failure-prone work.

Delivery is at least once: a worker that dies loses its lease and the job runs again, so every
handler must be safe to run twice. A handler opens its own short transactions with
``unit_of_work`` instead of holding one open for the whole job.
"""

import logging
import socket
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import Index, Text, and_, case, exists, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, aliased, mapped_column, sessionmaker

from filamentry.core.clock import utc_now
from filamentry.core.correlation import correlation, current_correlation_id
from filamentry.core.database import Base, IdMixin, TimestampMixin, unit_of_work
from filamentry.core.ids import new_id

logger = logging.getLogger(__name__)

LEASE = timedelta(minutes=5)
RETRY_BASE_S = 10


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Job(IdMixin, TimestampMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        Index("ix_jobs_claim", "status", "run_after"),
        # At most one waiting job per dedupe key. A request made while such a job is already
        # running waits its turn: the running one may have read the old data.
        Index(
            "uq_jobs_waiting_dedupe_key",
            "dedupe_key",
            unique=True,
            postgresql_where=text("status = 'queued'"),
        ),
    )

    kind: Mapped[str]
    payload: Mapped[dict[str, Any]]
    dedupe_key: Mapped[str | None]
    status: Mapped[str] = mapped_column(default=JobStatus.QUEUED)
    attempts: Mapped[int] = mapped_column(default=0)
    max_attempts: Mapped[int] = mapped_column(default=3)
    run_after: Mapped[datetime] = mapped_column(default=utc_now)
    lease_until: Mapped[datetime | None]
    lease_token: Mapped[UUID | None]
    worker: Mapped[str | None]
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    error: Mapped[str | None] = mapped_column(Text)
    correlation_id: Mapped[str | None]
    finished_at: Mapped[datetime | None]


class JobCancelled(Exception):
    """Raised by ``JobContext.checkpoint`` when the owner cancelled the job."""


class JobReleased(Exception):
    """Raised by ``JobContext.checkpoint`` when the worker stops: the job continues elsewhere."""


class PermanentJobError(Exception):
    """The job can never succeed (for example a corrupt file): fail now, do not retry."""


@dataclass(frozen=True)
class JobContext:
    job_id: UUID
    attempt: int
    lease_token: UUID
    session_factory: sessionmaker[Session]
    is_stopping: Callable[[], bool] = lambda: False

    def checkpoint(self) -> None:
        """Extends the lease and stops a cancelled job. Call between steps of long work.

        Let its exceptions pass: they end the run in the right state.
        """
        with unit_of_work(self.session_factory) as session:
            cancelled = session.execute(
                update(Job)
                .where(Job.id == self.job_id, Job.lease_token == self.lease_token)
                .values(lease_until=utc_now() + LEASE)
                .returning(Job.cancel_requested)
            ).scalar_one_or_none()

        # None: another worker took over after our lease ran out, so this run must stop too.
        if cancelled is None or cancelled:
            raise JobCancelled

        if self.is_stopping():
            raise JobReleased


class Lane(StrEnum):
    """Independent queues, so slow work in one never delays another. One job at a time per lane."""

    DEFAULT = "default"
    PARSING = "parsing"  # untrusted files
    ASK = "ask"  # the owner is waiting for an answer
    DETECTION = "detection"  # only the newest frame matters
    BACKGROUND = "background"  # may wait, for example tag suggestions


type JobHandler = Callable[[JobContext, dict[str, Any]], None]


@dataclass(frozen=True)
class LoopTask:
    """Frequent housekeeping, such as reading the printer. One worker at a time runs it.

    A round that takes longer than ``max_run_s`` counts as hung and restarts the worker, so give
    outside calls a shorter timeout and slow rounds, such as a folder scan, a higher limit.
    """

    name: str
    interval_s: float
    run: Callable[[sessionmaker[Session]], None]
    max_run_s: float = 120


@dataclass
class JobRegistry:
    handlers: dict[str, JobHandler] = field(default_factory=dict)
    lanes: dict[str, Lane] = field(default_factory=dict)
    loops: list[LoopTask] = field(default_factory=list)

    def handler(self, kind: str, function: JobHandler, lane: Lane = Lane.DEFAULT) -> None:
        if kind in self.handlers:
            raise ValueError(f"Duplicate job kind {kind}")
        self.handlers[kind] = function
        self.lanes[kind] = lane

    def kinds(self, lane: Lane | None = None) -> list[str]:
        return sorted(kind for kind, of in self.lanes.items() if lane is None or of is lane)

    def loop(self, task: LoopTask) -> None:
        self.loops.append(task)


def enqueue(
    session: Session,
    kind: str,
    payload: dict[str, Any],
    *,
    dedupe_key: str | None = None,
    run_after: datetime | None = None,
    max_attempts: int = 3,
) -> UUID:
    """Adds a job in the caller's transaction.

    With a ``dedupe_key``, a job that is still waiting absorbs the request and its ID is returned.
    A job that is already running does not: one follow-up waits until it has finished.
    """
    job_id = new_id()
    now = utc_now()
    created = session.execute(
        insert(Job)
        .values(
            id=job_id,
            kind=kind,
            payload=payload,
            dedupe_key=dedupe_key,
            status=JobStatus.QUEUED,
            attempts=0,
            max_attempts=max_attempts,
            run_after=run_after or now,
            cancel_requested=False,
            correlation_id=current_correlation_id(),
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing(
            index_elements=[Job.dedupe_key],
            index_where=text("status = 'queued'"),
        )
        .returning(Job.id)
    ).scalar_one_or_none()

    if created is not None:
        return created

    waiting = session.execute(
        select(Job.id)
        .where(Job.dedupe_key == dedupe_key, Job.status == JobStatus.QUEUED)
        # Locked until this transaction ends, so the job cannot start before our data is stored.
        .with_for_update()
    ).scalar_one_or_none()

    # The waiting job was started between the two statements, so a follow-up has room again.
    return waiting or enqueue(
        session,
        kind,
        payload,
        dedupe_key=dedupe_key,
        run_after=run_after,
        max_attempts=max_attempts,
    )


def request_cancel(session: Session, job_id: UUID) -> bool:
    """Cancels a waiting job at once and asks a running one to stop. False when it is over."""
    now = utc_now()
    is_waiting = Job.status == JobStatus.QUEUED

    # One statement: a job that moves between waiting and running cannot slip through.
    found = session.execute(
        update(Job)
        .where(Job.id == job_id, Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]))
        .values(
            cancel_requested=True,
            status=case((is_waiting, JobStatus.CANCELLED), else_=Job.status),
            finished_at=case((is_waiting, now), else_=Job.finished_at),
            updated_at=now,
        )
        .returning(Job.id)
    ).scalar_one_or_none()

    return found is not None


@dataclass(frozen=True)
class _ClaimedJob:
    id: UUID
    kind: str
    payload: dict[str, Any]
    attempt: int
    max_attempts: int
    lease_token: UUID
    correlation_id: str | None


def _claim(factory: sessionmaker[Session], kinds: list[str]) -> _ClaimedJob | None:
    now = utc_now()
    running = aliased(Job)
    same_key_is_running = exists().where(
        running.dedupe_key == Job.dedupe_key, running.status == JobStatus.RUNNING
    )
    claimable = or_(
        and_(Job.status == JobStatus.QUEUED, Job.run_after <= now, ~same_key_is_running),
        and_(Job.status == JobStatus.RUNNING, Job.lease_until < now),
    )

    with unit_of_work(factory) as session:
        job = session.execute(
            select(Job)
            .where(claimable, Job.kind.in_(kinds))
            .order_by(Job.run_after, Job.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        ).scalar_one_or_none()

        if job is None:
            return None

        # A job whose worker died on the last allowed attempt must not run forever.
        if job.status == JobStatus.RUNNING and (
            job.attempts >= job.max_attempts or job.cancel_requested
        ):
            job.status = JobStatus.CANCELLED if job.cancel_requested else JobStatus.FAILED
            job.error = job.error or "The worker stopped before the job finished."
            job.finished_at = now
            job.lease_token = None
            return None

        job.status = JobStatus.RUNNING
        job.attempts += 1
        job.lease_until = now + LEASE
        job.lease_token = new_id()
        job.worker = socket.gethostname()

        return _ClaimedJob(
            id=job.id,
            kind=job.kind,
            payload=job.payload,
            attempt=job.attempts,
            max_attempts=job.max_attempts,
            lease_token=job.lease_token,
            correlation_id=job.correlation_id,
        )


def _finish(
    factory: sessionmaker[Session],
    claimed: _ClaimedJob,
    status: JobStatus,
    *,
    error: str | None = None,
) -> None:
    now = utc_now()

    # The lease token keeps a worker that lost its lease from overwriting the newer run.
    with unit_of_work(factory) as session:
        session.execute(
            update(Job)
            .where(Job.id == claimed.id, Job.lease_token == claimed.lease_token)
            .values(
                status=status,
                error=error,
                lease_until=None,
                lease_token=None,
                updated_at=now,
                finished_at=now,
            )
        )


def _requeue(
    factory: sessionmaker[Session],
    claimed: _ClaimedJob,
    *,
    error: str | None,
    run_after: datetime,
    counts_as_attempt: bool,
) -> None:
    """Puts the job back, unless it was cancelled or a newer request already waits for its key."""
    try:
        with unit_of_work(factory) as session:
            job = session.execute(
                select(Job)
                .where(Job.id == claimed.id, Job.lease_token == claimed.lease_token)
                .with_for_update()
            ).scalar_one_or_none()

            if job is None:
                return

            if job.cancel_requested:
                job.status = JobStatus.CANCELLED
                job.finished_at = utc_now()
            else:
                job.status = JobStatus.QUEUED
                job.run_after = run_after

            if not counts_as_attempt:
                job.attempts -= 1

            job.error = error
            job.lease_until = None
            job.lease_token = None
    except IntegrityError:
        # The unique index: the waiting job does the same work, with newer data.
        _finish(
            factory,
            claimed,
            JobStatus.FAILED if error else JobStatus.CANCELLED,
            error=error or "Replaced by a newer request.",
        )


def _error_text(text: str) -> str:
    """PostgreSQL text cannot hold a NUL character, which damaged files do bring along."""
    return text.replace("\x00", "")[:2000]


def _describe_unexpected(error: Exception) -> str:
    """No message: it may quote private data. The log has the details under the correlation ID."""
    return f"Unexpected problem ({type(error).__name__}). The worker log has the details."


def run_next_job(
    factory: sessionmaker[Session],
    registry: JobRegistry,
    lane: Lane | None = None,
    is_stopping: Callable[[], bool] = lambda: False,
) -> bool:
    """Runs one due job to its end. Returns False when nothing was due."""
    claimed = _claim(factory, registry.kinds(lane))

    if claimed is None:
        return False

    context = JobContext(claimed.id, claimed.attempt, claimed.lease_token, factory, is_stopping)

    with correlation(claimed.correlation_id):
        try:
            registry.handlers[claimed.kind](context, claimed.payload)
        except JobCancelled:
            _finish(factory, claimed, JobStatus.CANCELLED)
        except JobReleased:
            _requeue(factory, claimed, error=None, run_after=utc_now(), counts_as_attempt=False)
        except PermanentJobError as error:
            _finish(factory, claimed, JobStatus.FAILED, error=_error_text(str(error)))
        except Exception as error:
            logger.exception("Job %s (%s) failed", claimed.id, claimed.kind)

            if claimed.attempt >= claimed.max_attempts:
                _finish(factory, claimed, JobStatus.FAILED, error=_describe_unexpected(error))
            else:
                delay = timedelta(seconds=RETRY_BASE_S * 4 ** (claimed.attempt - 1))
                _requeue(
                    factory,
                    claimed,
                    error=_describe_unexpected(error),
                    run_after=utc_now() + delay,
                    counts_as_attempt=True,
                )
        else:
            _finish(factory, claimed, JobStatus.SUCCEEDED)

    return True
