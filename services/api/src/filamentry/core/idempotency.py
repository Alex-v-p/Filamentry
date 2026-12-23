"""Replays are harmless, and a page that got no answer can ask what happened to its save.

Every key ends in one of two places, never in both: ``IdempotencyRecord`` when its request was
saved, ``UnsavedRequest`` when it was refused or closed. A transaction-level lock on the key keeps
the request, a repeat of it and the look-up apart.
"""

import logging
from collections.abc import Callable
from datetime import datetime
from enum import StrEnum
from hashlib import sha256
from json import dumps
from typing import Annotated, Any

from fastapi import Depends, Header, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Mapped, Session, mapped_column

from filamentry.core.clock import utc_now
from filamentry.core.database import Base, CreatedMixin, unit_of_work
from filamentry.core.errors import ConflictError, Problem

logger = logging.getLogger(__name__)

REQUEST_CLOSED = "request_closed"
KEY_REUSED = "idempotency_key_reused"

# How long a refusal waits for its key. A look-up is done at once; a slow repeat is not waited for.
REFUSAL_LOCK_TIMEOUT = "2s"

# The same limits for the header and for the look-up's address, so every key can be looked up.
KEY_LIMITS: dict[str, Any] = {
    "min_length": 8,
    "max_length": 200,
    "pattern": r"^[A-Za-z0-9._:-]+$",
}


class IdempotencyRecord(CreatedMixin, Base):
    """A request that was saved, with its answer. Written in the request's own transaction."""

    __tablename__ = "idempotency_records"

    scope: Mapped[str] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(primary_key=True, index=True)
    fingerprint: Mapped[str]
    result: Mapped[dict[str, Any]]


class UnsavedRequest(CreatedMixin, Base):
    """A key under which nothing was saved.

    ``problem`` is why the request was refused, when it was. ``closed_at`` is set once the look-up
    told a page that nothing was saved: from then on the key can never save anything.
    """

    __tablename__ = "unsaved_requests"

    key: Mapped[str] = mapped_column(primary_key=True)
    problem: Mapped[dict[str, Any] | None]
    closed_at: Mapped[datetime | None]


class SaveState(StrEnum):
    DONE = "done"
    REFUSED = "refused"
    # Not finished yet. Ask again.
    WORKING = "working"
    # Nothing was saved, and a late first request with this key will be refused.
    CLOSED = "closed"


class SaveOutcome(BaseModel):
    """What happened to one save. ``result`` belongs to done, ``problem`` to refused."""

    state: SaveState
    result: dict[str, Any] | None = None
    problem: Problem | None = None


class NoResult(BaseModel):
    """The stored answer of a change that has nothing to tell beyond that it was done."""


# --- The key of a request -----------------------------------------------------------------------


async def _read_key(
    request: Request, key: Annotated[str, Header(alias="Idempotency-Key", **KEY_LIMITS)]
) -> str:
    # The error handler calls this once the refused request has rolled back. Only routes that take
    # a key store a refusal, and only after the session check, which runs before this.
    request.state.remember_refusal = lambda problem: remember_refusal(key, problem)

    return key


# Every request that creates or changes something requires this header; the client reuses the key
# when it retries.
IdempotencyKey = Annotated[str, Depends(_read_key)]


def _lock_id(key: str) -> Any:
    return func.hashtextextended(f"save:{key}", 0)


def hold_key(session: Session, key: str) -> None:
    """Holds the key until the transaction ends, and waits for another request that holds it.

    ``run_once`` does this itself. Call it earlier when slow work, such as storing an upload, comes
    first; otherwise a look-up in that time closes the key.
    """
    session.execute(select(func.pg_advisory_xact_lock(_lock_id(key))))


def _try_to_hold_key(session: Session, key: str) -> bool:
    return bool(session.scalar(select(func.pg_try_advisory_xact_lock(_lock_id(key)))))


def _saved(session: Session, key: str) -> IdempotencyRecord | None:
    # At most one: a key used in a second scope is refused.
    return session.scalars(
        select(IdempotencyRecord).where(IdempotencyRecord.key == key)
    ).one_or_none()


def _unsaved(session: Session, key: str) -> UnsavedRequest | None:
    return session.get(UnsavedRequest, key, populate_existing=True)


# --- Saving -------------------------------------------------------------------------------------


def fingerprint(value: BaseModel | dict[str, Any]) -> str:
    data = value.model_dump(mode="json") if isinstance(value, BaseModel) else value
    canonical = dumps(data, sort_keys=True, separators=(",", ":"), default=str)

    return sha256(canonical.encode()).hexdigest()


def run_once[T: BaseModel](
    session: Session,
    *,
    scope: str,
    key: str,
    request: BaseModel | dict[str, Any],
    result_type: type[T],
    operation: Callable[[], T],
) -> T:
    """Runs ``operation`` once per key inside the caller's transaction.

    A concurrent duplicate waits until the first transaction ends. A key reused for a different
    request is a client bug and is refused. ``scope`` includes the target ID when the URL names
    one, for example ``spools.weigh:<spool id>``. The result is stored and can be looked up, so it
    holds no secrets.
    """
    hold_key(session, key)

    unsaved = _unsaved(session, key)

    if unsaved is not None and unsaved.closed_at is not None:
        raise ConflictError(
            "This request arrived too late, so nothing was changed. Try again.",
            code=REQUEST_CLOSED,
        )

    request_fingerprint = fingerprint(request)
    saved = _saved(session, key)

    if saved is not None:
        if (saved.scope, saved.fingerprint) != (scope, request_fingerprint):
            raise ConflictError(
                "This request key was already used for a different change.", code=KEY_REUSED
            )

        return result_type.model_validate(saved.result)

    result = operation()

    # Refused before, and nobody was told yet: this time it worked.
    if unsaved is not None:
        session.delete(unsaved)

    session.add(
        IdempotencyRecord(
            scope=scope,
            key=key,
            fingerprint=request_fingerprint,
            result=result.model_dump(mode="json"),
        )
    )

    return result


def change_once(
    session: Session,
    *,
    scope: str,
    key: str,
    request: BaseModel | dict[str, Any],
    operation: Callable[[], object],
) -> None:
    """``run_once`` for a change to something the URL names; the route reads its answer afresh."""

    def change() -> NoResult:
        operation()

        return NoResult()

    run_once(
        session,
        scope=scope,
        key=key,
        request=request,
        result_type=NoResult,
        operation=change,
    )


# --- What happened to a save --------------------------------------------------------------------


def remember_refusal(key: str, problem: Problem) -> None:
    """Keeps why a request was refused, in a transaction of its own: the request rolled back.

    The rollback also released the key, so somebody can come in between:

    - A look-up closed the key and answered "closed". That stays true, because nothing was saved
      and nothing will be. The reason is added, so the next look-up can name it.
    - A look-up is still busy. Its answer will be "closed", so the reason waits for it.
    - A repeat of the request was saved. Its outcome counts, not this one.
    """
    # These say something about the key itself, not about what the request asked for.
    if problem.code in (REQUEST_CLOSED, KEY_REUSED):
        return

    try:
        with unit_of_work() as session:
            session.execute(select(func.set_config("lock_timeout", REFUSAL_LOCK_TIMEOUT, True)))
            hold_key(session, key)

            if _saved(session, key) is not None:
                return

            unsaved = _unsaved(session, key)

            if unsaved is None:
                unsaved = UnsavedRequest(key=key)
                session.add(unsaved)

            unsaved.problem = problem.model_dump(mode="json")
    except SQLAlchemyError:
        # Also when a repeat held the key for too long. The owner still gets the refusal itself,
        # and a look-up says "closed", which is true, or what became of the repeat.
        logger.warning("Could not keep the reason of a refused request", exc_info=True)


def look_up_save(session: Session, key: str) -> SaveOutcome:
    """What happened to the request with this key. Anything but done or working closes the key.

    A page acts on this answer: it unlocks its fields or sends corrected values with a new key. So
    a request that was slow to arrive may not be saved after all.

    "Working" means that something holds the key. That can also be another look-up, or a refusal
    being stored; both take a moment, so asking again gives the real outcome.
    """
    if not _try_to_hold_key(session, key):
        return SaveOutcome(state=SaveState.WORKING)

    saved = _saved(session, key)

    if saved is not None:
        return SaveOutcome(state=SaveState.DONE, result=saved.result)

    unsaved = _unsaved(session, key)

    if unsaved is None:
        unsaved = UnsavedRequest(key=key)
        session.add(unsaved)

    if unsaved.closed_at is None:
        unsaved.closed_at = utc_now()

    if unsaved.problem is None:
        return SaveOutcome(state=SaveState.CLOSED)

    return SaveOutcome(state=SaveState.REFUSED, problem=Problem.model_validate(unsaved.problem))
