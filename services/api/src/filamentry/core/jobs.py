"""A PostgreSQL-backed job queue for slow or failure-prone work.

Delivery is at least once: a worker that dies loses its lease and the job runs again, so every
handler must be safe to run twice. A handler opens its own short transactions with
``unit_of_work`` instead of holding one open for the whole job.

Two counters keep a bad job apart from a bad moment. ``attempts`` counts the runs that failed by
themselves. ``lost_runs`` counts the runs in a row that nobody finished, because the worker was
killed or the database went away; those say nothing about the job, but they are limited too.
"""

import logging
import socket
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import Index, Text, and_, case, delete, exists, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, aliased, mapped_column, sessionmaker

from filamentry.core.clock import utc_now
from filamentry.core.correlation import correlation, current_correlation_id
from filamentry.core.database import Base, IdMixin, TimestampMixin, unit_of_work
from filamentry.core.ids import new_id
from filamentry.core.outages import CommitUnansweredError, is_database_outage

logger = logging.getLogger(__name__)

# How long a job stays with a worker that gives no sign of life. A living worker renews the lease
# in time, however long the job takes, so only the job of a worker that is gone is taken over.
LEASE_DURATION = timedelta(seconds=60)
RENEWALS_PER_LEASE = 4
# A job that ends every worker, for example by using up its memory, must not run forever.
MAX_LOST_RUNS = 5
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
    lost_runs: Mapped[int] = mapped_column(default=0)
    run_after: Mapped[datetime] = mapped_column(default=utc_now)
    lease_until: Mapped[datetime | None]
    lease_token: Mapped[UUID | None]
    worker: Mapped[str | None]
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    error: Mapped[str | None] = mapped_column(Text)
    correlation_id: Mapped[str | None]
    finished_at: Mapped[datetime | None]

    @property
    def ended_by_worker_stops(self) -> bool:
        """Given up without a verdict on the work itself: the owner can simply try again."""
        return self.status == JobStatus.FAILED and self.lost_runs >= MAX_LOST_RUNS


class JobCancelled(Exception):
    """Raised by ``JobContext``: the owner cancelled the job, or another worker has it now."""


class JobReleased(Exception):
    """Raised by ``JobContext`` when the worker stops: the job continues later, at no cost."""


class JobGivesWay(JobReleased):
    """Raised by a long job itself, so that the jobs that wait go first."""


class PermanentJobError(Exception):
    """The job can never succeed (for example a corrupt file): fail now, do not retry."""


def is_lost_run(error: Exception) -> bool:
    """Whether a run broke off because the database went away, which is not the job's fault."""
    return isinstance(error, CommitUnansweredError) or is_database_outage(error)


def _renew_lease(factory: sessionmaker[Session], job_id: UUID, lease_token: UUID) -> bool | None:
    """Whether the owner cancelled the job. None: another worker has it now, or it is over."""
    with unit_of_work(factory) as session:
        return session.execute(
            update(Job)
            .where(Job.id == job_id, Job.lease_token == lease_token)
            .values(lease_until=utc_now() + LEASE_DURATION)
            .returning(Job.cancel_requested)
        ).scalar_one_or_none()


@dataclass(frozen=True)
class JobContext:
    """What a handler knows about its run. Long work calls one of the two methods regularly.

    Let their exceptions pass: they end the run in the right state.
    """

    job_id: UUID
    attempt: int
    lease_token: UUID
    session_factory: sessionmaker[Session]
    is_stopping: Callable[[], bool] = lambda: False
    on_progress: Callable[[], None] = lambda: None
    # Whether another worker is known to have the job by now.
    is_taken_over: Callable[[], bool] = lambda: False
    has_priority_work: Callable[[], bool] = lambda: False

    def checkpoint(self) -> None:
        """Between steps: stops a job that was cancelled or taken over, and reports progress."""
        cancelled = _renew_lease(self.session_factory, self.job_id, self.lease_token)

        # None: another worker took over after our lease ran out, so this run must stop too.
        if cancelled is None or cancelled:
            raise JobCancelled

        self.report_progress()

    def report_progress(self) -> None:
        """During a step: tells the worker that the job is slow, not hung, and stops with it.

        It also stops when the renewals of the lease found that another worker has the job.
        It leaves the database alone, so call it as often as you like, but only while the work
        really moves on or has a time limit of its own. A job that stays silent counts as hung.
        """
        self.on_progress()

        if self.is_taken_over():
            raise JobCancelled

        if self.is_stopping():
            raise JobReleased


class Lane(StrEnum):
    """Independent queues, so slow work in one never delays another. One job at a time per lane."""

    DEFAULT = "default"
    PARSING = "parsing"  # untrusted files
    ASK = "ask"  # the owner is waiting for an answer
    DETECTION = "detection"  # only the newest frame matters
    PLANNING = "planning"  # the solver: minutes of work for one processor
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
    priorities: dict[str, int] = field(default_factory=dict)

    def handler(
        self, kind: str, function: JobHandler, lane: Lane = Lane.DEFAULT, *, priority: int = 0
    ) -> None:
        if kind in self.handlers:
            raise ValueError(f"Duplicate job kind {kind}")
        self.handlers[kind] = function
        self.lanes[kind] = lane
        self.priorities[kind] = priority

    def kinds(self, lane: Lane | None = None) -> list[str]:
        return sorted(kind for kind, of in self.lanes.items() if lane is None or of is lane)

    def loop(self, task: LoopTask) -> None:
        self.loops.append(task)


def forget_done(session: Session, kind: str, *, before: datetime) -> None:
    """For a kind that comes back all the time and that nobody looks at again. Failed ones stay."""
    session.execute(
        delete(Job).where(
            Job.kind == kind, Job.status == JobStatus.SUCCEEDED, Job.finished_at < before
        )
    )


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
            lost_runs=0,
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


def change_job_kind(
    session: Session, job_id: UUID, kind: str, *, lease_token: UUID | None = None
) -> None:
    """Change which registered handler will next claim a queued or locally owned job."""
    job = update(Job).where(Job.id == job_id)
    if lease_token is None:
        job = job.where(Job.status == JobStatus.QUEUED)
    else:
        job = job.where(Job.lease_token == lease_token, Job.status == JobStatus.RUNNING)

    session.execute(job.values(kind=kind))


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
    lost_runs: int
    lease_token: UUID
    correlation_id: str | None


def _claim(
    factory: sessionmaker[Session], kinds: list[str], priorities: dict[str, int]
) -> _ClaimedJob | None:
    now = utc_now()
    running = aliased(Job)
    same_key_is_running = exists().where(
        running.dedupe_key == Job.dedupe_key, running.status == JobStatus.RUNNING
    )
    claimable = or_(
        and_(Job.status == JobStatus.QUEUED, Job.run_after <= now, ~same_key_is_running),
        and_(Job.status == JobStatus.RUNNING, Job.lease_until < now),
    )

    ranking = {kind: priorities[kind] for kind in kinds if priorities[kind]}
    query = select(Job).where(claimable, Job.kind.in_(kinds))
    if ranking:
        query = query.order_by(case(ranking, value=Job.kind, else_=0))

    with unit_of_work(factory) as session:
        job = session.execute(
            query.order_by(Job.run_after, Job.id).limit(1).with_for_update(skip_locked=True)
        ).scalar_one_or_none()

        if job is None:
            return None

        if job.status == JobStatus.RUNNING:
            # Its worker is gone. The run never ended, so it does not count as an attempt.
            job.attempts -= 1
            job.lost_runs += 1

            if job.cancel_requested or job.lost_runs >= MAX_LOST_RUNS:
                job.status = JobStatus.CANCELLED if job.cancel_requested else JobStatus.FAILED
                job.error = "The worker stopped before the job finished."
                job.finished_at = now
                job.lease_until = None
                job.lease_token = None
                return None

        job.status = JobStatus.RUNNING
        job.attempts += 1
        job.lease_until = now + LEASE_DURATION
        job.lease_token = new_id()
        job.worker = socket.gethostname()

        return _ClaimedJob(
            id=job.id,
            kind=job.kind,
            payload=job.payload,
            attempt=job.attempts,
            max_attempts=job.max_attempts,
            lost_runs=job.lost_runs,
            lease_token=job.lease_token,
            correlation_id=job.correlation_id,
        )


@contextmanager
def _lease_kept(factory: sessionmaker[Session], claimed: _ClaimedJob) -> Iterator[threading.Event]:
    """Renews the lease beside the handler, so that it only runs out when the process is gone.

    It says nothing about the handler: noticing one that hangs is up to the worker. The event it
    gives is set when another worker turns out to have the job, after a lease that ran out.
    """
    ended = threading.Event()
    taken_over = threading.Event()
    interval_s = LEASE_DURATION.total_seconds() / RENEWALS_PER_LEASE

    def keep_renewing() -> None:
        while not ended.wait(interval_s):
            try:
                if _renew_lease(factory, claimed.id, claimed.lease_token) is None:
                    taken_over.set()
                    return
            except Exception as error:
                # The next round tries again: the job is still ours unless another worker took it.
                logger.warning("Job %s: no lease renewal (%s)", claimed.id, type(error).__name__)

    # Daemon, and not waited for: a renewal that hangs on the database must not hold up a stop.
    threading.Thread(target=keep_renewing, name=f"lease-{claimed.id}", daemon=True).start()

    try:
        yield taken_over
    finally:
        ended.set()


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


class _RunEnd(StrEnum):
    """How a run ended that leaves work to do."""

    FAILED = "failed"  # costs an attempt
    RELEASED = "released"  # the worker stops
    LOST = "lost"  # the database went away


def _requeue(
    factory: sessionmaker[Session],
    claimed: _ClaimedJob,
    *,
    error: str | None,
    run_after: datetime | None,
    ended: _RunEnd = _RunEnd.FAILED,
) -> None:
    """Puts the job back, unless it was cancelled or a newer request already waits for its key.

    A job that lost too many runs in a row is given up as well. ``run_after`` None: it keeps its
    place before newer jobs.
    """
    try:
        with unit_of_work(factory) as session:
            job = session.execute(
                select(Job)
                .where(Job.id == claimed.id, Job.lease_token == claimed.lease_token)
                .with_for_update()
            ).scalar_one_or_none()

            if job is None:
                return

            if ended is not _RunEnd.FAILED:
                job.attempts -= 1

            # A run that came to an orderly end shows that the job does not end its workers.
            job.lost_runs = job.lost_runs + 1 if ended is _RunEnd.LOST else 0

            if job.cancel_requested:
                job.status = JobStatus.CANCELLED
                job.finished_at = utc_now()
            elif job.lost_runs >= MAX_LOST_RUNS:
                job.status = JobStatus.FAILED
                job.finished_at = utc_now()
            else:
                job.status = JobStatus.QUEUED

                if run_after is not None:
                    job.run_after = run_after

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


def _put_back_after_outage(
    factory: sessionmaker[Session], claimed: _ClaimedJob, outage: Exception
) -> None:
    """Most outages are over at once, and then the job need not wait until its lease ends."""
    try:
        _requeue(
            factory,
            claimed,
            error=_describe_unexpected(outage),
            run_after=utc_now() + _retry_delay(claimed.lost_runs),
            ended=_RunEnd.LOST,
        )
    except Exception as error:
        if not is_lost_run(error):
            raise

        # Nothing can be written down now. The lease runs out, which counts the lost run as well.
        logger.warning("Job %s waits for the end of its lease", claimed.id)


def _retry_delay(earlier_tries: int) -> timedelta:
    return timedelta(seconds=RETRY_BASE_S * 4**earlier_tries)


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
    on_progress: Callable[[], None] = lambda: None,
) -> bool:
    """Runs one due job to its end. Returns False when nothing was due.

    ``on_progress`` is called each time the job shows that it is still getting somewhere.
    """
    kinds = registry.kinds(lane)
    claimed = _claim(factory, kinds, registry.priorities)

    if claimed is None:
        return False

    def has_priority_work() -> bool:
        with factory() as session:
            kind = session.scalar(select(Job.kind).where(Job.id == claimed.id))
            priority = registry.priorities.get(kind if kind is not None else claimed.kind, 0)
            higher = [kind for kind in kinds if registry.priorities[kind] < priority]
            return bool(
                higher
                and session.scalar(
                    select(
                        exists().where(
                            Job.kind.in_(higher),
                            Job.status == JobStatus.QUEUED,
                            Job.run_after <= utc_now(),
                        )
                    )
                )
            )

    with correlation(claimed.correlation_id), _lease_kept(factory, claimed) as taken_over:
        context = JobContext(
            claimed.id,
            claimed.attempt,
            claimed.lease_token,
            factory,
            is_stopping,
            on_progress,
            taken_over.is_set,
            has_priority_work,
        )

        try:
            registry.handlers[claimed.kind](context, claimed.payload)
        except JobCancelled:
            _finish(factory, claimed, JobStatus.CANCELLED)
        except JobReleased as released:
            run_after = utc_now() if isinstance(released, JobGivesWay) else None
            _requeue(factory, claimed, error=None, run_after=run_after, ended=_RunEnd.RELEASED)
        except PermanentJobError as error:
            _finish(factory, claimed, JobStatus.FAILED, error=_error_text(str(error)))
        except Exception as error:
            logger.exception("Job %s (%s) failed", claimed.id, claimed.kind)

            if is_lost_run(error):
                _put_back_after_outage(factory, claimed, error)
            elif claimed.attempt >= claimed.max_attempts:
                _finish(factory, claimed, JobStatus.FAILED, error=_describe_unexpected(error))
            else:
                _requeue(
                    factory,
                    claimed,
                    error=_describe_unexpected(error),
                    run_after=utc_now() + _retry_delay(claimed.attempt - 1),
                )
        else:
            _finish(factory, claimed, JobStatus.SUCCEEDED)

    return True
