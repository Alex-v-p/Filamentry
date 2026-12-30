"""Replays are harmless, and a page that got no answer can ask what happened to its save.

Every key ends in one of two places, never in both: ``IdempotencyRecord`` when its request was
saved, ``UnsavedRequest`` when it was refused or closed. Both are final. A transaction-level lock on
the key keeps the request, a repeat of it and the look-up apart.
"""

import logging
from collections.abc import Callable, Collection
from enum import StrEnum
from hashlib import sha256
from json import dumps
from typing import Annotated, Any

from fastapi import Depends, Header, Request
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Mapped, Session, mapped_column

from filamentry.core.database import Base, CreatedMixin, SessionDep, unit_of_work
from filamentry.core.errors import ConflictError, Problem

logger = logging.getLogger(__name__)

REQUEST_CLOSED = "request_closed"
KEY_REUSED = "idempotency_key_reused"

# These come before the change itself was judged, or say that the same request may work later.
NOT_ABOUT_THE_CHANGE = {401, 429}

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
    """A key under which nothing was saved, and never will be.

    ``problem`` is why the request was refused. Without one, a look-up closed the key before any
    request with it was decided.
    """

    __tablename__ = "unsaved_requests"

    key: Mapped[str] = mapped_column(primary_key=True)
    problem: Mapped[dict[str, Any] | None]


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


def _read_key(
    request: Request,
    session: SessionDep,
    key: Annotated[str, Header(alias="Idempotency-Key", **KEY_LIMITS)],
) -> str:
    """Looks the key up before anything else of the request; only the session check runs earlier.

    So a key that ended is refused whatever the request holds, and a look-up during slow work, such
    as storing an upload, hears "working".
    """
    # The error handler calls this once the refused request has rolled back.
    request.state.remember_refusal = lambda problem: remember_refusal(key, problem)

    _hold_open_key(session, key)

    return key


# Every request that creates or changes something requires this header; the client reuses the key
# when it retries.
IdempotencyKey = Annotated[str, Depends(_read_key)]


def _lock_id(key: str) -> Any:
    return func.hashtextextended(f"save:{key}", 0)


def hold_key(session: Session, key: str) -> None:
    """Holds the key until the transaction ends, and waits for another request that holds it.

    ``IdempotencyKey`` and ``run_once`` do this themselves; holding it again changes nothing.
    """
    session.execute(select(func.pg_advisory_xact_lock(_lock_id(key))))


def try_to_hold_key(session: Session, key: str) -> bool:
    """False when another request holds the key: its outcome is not known yet."""
    return bool(session.scalar(select(func.pg_try_advisory_xact_lock(_lock_id(key)))))


def _hold_open_key(session: Session, key: str) -> None:
    """Holds the key, unless it ended without a save."""
    hold_key(session, key)

    if _unsaved(session, key) is not None:
        raise ConflictError(
            "This request arrived too late, so nothing was changed. Try again.",
            code=REQUEST_CLOSED,
        )


def _saved(session: Session, key: str) -> IdempotencyRecord | None:
    # At most one: a key used in a second scope is refused.
    return session.scalars(
        select(IdempotencyRecord).where(IdempotencyRecord.key == key)
    ).one_or_none()


def was_saved(session: Session, *, scope: str, key: str) -> bool:
    saved = _saved(session, key)

    return saved is not None and saved.scope == scope


def _unsaved(session: Session, key: str) -> UnsavedRequest | None:
    return session.get(UnsavedRequest, key, populate_existing=True)


# --- Saving -------------------------------------------------------------------------------------


def fingerprint(value: BaseModel | dict[str, Any], *, partial: bool = False) -> str:
    """Only opt in for patch semantics. Old keys include defaults, even for nested models."""
    data = (
        value.model_dump(mode="json", exclude_unset=partial)
        if isinstance(value, BaseModel)
        else value
    )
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
    partial: bool = False,
    previous_payload: Callable[[], dict[str, Any] | None] | None = None,
) -> T:
    """Runs ``operation`` once per key inside the caller's transaction.

    A concurrent duplicate waits until the first transaction ends. A key reused for a different
    request is a client bug and is refused. ``scope`` includes the target ID when the URL names
    one, for example ``spools.weigh:<spool id>``. The result is stored and can be looked up, so it
    holds no secrets.

    Everything that can refuse the request because of the present state belongs in ``operation``:
    a repeat of a saved request then gets its answer, also when the state has moved on.
    """
    _hold_open_key(session, key)

    request_fingerprint = fingerprint(request, partial=partial)
    saved = _saved(session, key)

    if saved is not None:
        matches = saved.fingerprint == request_fingerprint
        if saved.scope == scope and not matches and previous_payload is not None:
            old = previous_payload()
            matches = old is not None and saved.fingerprint == fingerprint(old)
        if saved.scope != scope or not matches:
            raise ConflictError(
                "This request key was already used for a different change.", code=KEY_REUSED
            )

        return result_type.model_validate(saved.result)

    result = operation()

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
    partial: bool = False,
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
        partial=partial,
    )


# --- What happened to a save --------------------------------------------------------------------


def _is_about_the_change(problem: Problem) -> bool:
    return (
        problem.code != KEY_REUSED
        and problem.status not in NOT_ABOUT_THE_CHANGE
        and problem.status < 500
    )


def keep_refusal(session: Session, key: str, problem: Problem) -> Problem:
    """Ends the key with this reason, in the caller's transaction. Returns the problem to answer.

    For a refusal that has something of its own to commit, such as a counted wrong password. The
    caller holds the key and saved nothing under it.
    """
    unsaved = _unsaved(session, key)

    if unsaved is None:
        unsaved = UnsavedRequest(key=key)
        session.add(unsaved)

    kept = problem.model_copy(update={"about_key": True})
    unsaved.problem = kept.model_dump(mode="json")

    return kept


def forget_unsaved(session: Session, keys: Collection[str]) -> None:
    """Forgets how these keys ended. Only for keys so old that nobody sends or asks them again."""
    session.execute(delete(UnsavedRequest).where(UnsavedRequest.key.in_(keys)))


def remember_refusal(key: str, problem: Problem) -> bool:
    """Ends the key with the reason of a refusal. Returns whether the key ended without a save.

    In a transaction of its own, because the request rolled back. That also released the key, so
    somebody can come in between:

    - A look-up closed the key and answered "closed". That stays true; the reason is added, so the
      next look-up can name it.
    - A look-up is still busy. Its answer will be "closed", so the reason waits for it.
    - A repeat of the request was saved. Its outcome counts, not this one.
    """
    if problem.code == REQUEST_CLOSED:
        return True

    if not _is_about_the_change(problem):
        return False

    try:
        with unit_of_work() as session:
            session.execute(select(func.set_config("lock_timeout", REFUSAL_LOCK_TIMEOUT, True)))
            hold_key(session, key)

            if _saved(session, key) is not None:
                return False

            keep_refusal(session, key, problem)
    except SQLAlchemyError:
        # Also when a repeat held the key for too long. The key may still be open, so the answer
        # does not claim that it ended; the page then looks it up.
        logger.warning("Could not keep the reason of a refused request", exc_info=True)

        return False

    return True


def known_outcome(session: Session, key: str) -> SaveOutcome | None:
    """How the key ended, or None while it is open. The caller holds the key."""
    saved = _saved(session, key)

    if saved is not None:
        return SaveOutcome(state=SaveState.DONE, result=saved.result)

    unsaved = _unsaved(session, key)

    if unsaved is None:
        return None

    if unsaved.problem is None:
        return SaveOutcome(state=SaveState.CLOSED)

    return SaveOutcome(state=SaveState.REFUSED, problem=Problem.model_validate(unsaved.problem))


def look_up_save(session: Session, key: str) -> SaveOutcome:
    """What happened to the request with this key. Anything but done or working ends the key.

    A page acts on this answer: it unlocks its fields or sends corrected values with a new key. So
    a request that was slow to arrive may not be saved after all.

    "Working" means that something holds the key. That can also be another look-up, or a refusal
    being stored; both take a moment, so asking again gives the real outcome.
    """
    if not try_to_hold_key(session, key):
        return SaveOutcome(state=SaveState.WORKING)

    outcome = known_outcome(session, key)

    if outcome is None:
        session.add(UnsavedRequest(key=key))

        return SaveOutcome(state=SaveState.CLOSED)

    return outcome
