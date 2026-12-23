"""Growing delay after failed attempts, per client address and over all of them together.

The failures of one address are a series until it signs in, stops for a while or the password is
reset. Whatever ends a series returns it, for the one entry it gets in the history.

Never a lockout: the only user must always get back in.
"""

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.auth.models import Throttle
from filamentry.core.clock import utc_now

FORGET_AFTER = timedelta(minutes=15)

# The row that counts everyone's failures together. No client address looks like this.
EVERYONE = "*"


@dataclass(frozen=True)
class Limit:
    free_failures: int  # typing mistakes cost nothing
    max_delay_s: int


PER_ADDRESS = Limit(free_failures=2, max_delay_s=30)

# ASSUMPTION(global-limit): guesses spread over many addresses are slowed too, but only gently,
# because this delay also reaches the owner while somebody else is guessing.
GLOBAL = Limit(free_failures=20, max_delay_s=5)


@dataclass(frozen=True)
class Counters:
    """The two counters one attempt is checked against."""

    address: Throttle
    everyone: Throttle


@dataclass(frozen=True)
class WrongTries:
    """A series of one address that ended. The address itself is told to nobody."""

    count: int
    last_at: datetime


def delay_after(failures: int, limit: Limit = PER_ADDRESS) -> timedelta:
    """Per address: 0, 0, 1, 2, 4, 8, 16, 30, 30, ... seconds."""
    if failures <= limit.free_failures:
        return timedelta(0)

    # The exponent is capped so a very long series cannot overflow.
    exponent = min(failures - limit.free_failures - 1, 10)

    return timedelta(seconds=min(2**exponent, limit.max_delay_s))


def _lock_row(session: Session, key: str) -> Throttle:
    now = utc_now()
    session.execute(
        insert(Throttle)
        .values(address=key, failures=0, blocked_until=now, last_failure_at=now)
        .on_conflict_do_nothing(index_elements=[Throttle.address])
    )

    return session.execute(
        select(Throttle).where(Throttle.address == key).with_for_update()
    ).scalar_one()


def lock(session: Session, address: str) -> Counters:
    """Both counters, locked so parallel guesses are checked one after the other.

    Always the global row first, so two attempts cannot wait for each other.
    """
    everyone = _lock_row(session, EVERYONE)

    return Counters(address=_lock_row(session, address), everyone=everyone)


def seconds_to_wait(counters: Counters) -> int:
    blocked_until = max(counters.address.blocked_until, counters.everyone.blocked_until)
    remaining = (blocked_until - utc_now()).total_seconds()

    return max(0, math.ceil(remaining))


def _is_forgotten(entry: Throttle) -> bool:
    return utc_now() - entry.last_failure_at > FORGET_AFTER


def _series(entry: Throttle) -> WrongTries | None:
    if entry.failures == 0:
        return None

    return WrongTries(count=entry.failures, last_at=entry.last_failure_at)


def _count(entry: Throttle, limit: Limit) -> None:
    now = utc_now()

    if _is_forgotten(entry):
        entry.failures = 0

    entry.failures += 1
    entry.last_failure_at = now
    entry.blocked_until = now + delay_after(entry.failures, limit)


def count_failure(counters: Counters) -> WrongTries | None:
    """Returns the earlier series of this address when it had already ended by itself."""
    ended = _series(counters.address) if _is_forgotten(counters.address) else None

    _count(counters.address, PER_ADDRESS)
    _count(counters.everyone, GLOBAL)

    return ended


def forget_address(session: Session, counters: Counters) -> WrongTries | None:
    """After a success. The global count stays: it says nothing about this address."""
    session.delete(counters.address)

    return _series(counters.address)


def _delete_addresses(session: Session, *conditions: ColumnElement[bool]) -> list[WrongTries]:
    """The caller holds the global row, so no attempt is using one of these."""
    deleted = session.scalars(
        delete(Throttle).where(Throttle.address != EVERYONE, *conditions).returning(Throttle)
    ).all()
    ended = [series for entry in deleted if (series := _series(entry))]

    return sorted(ended, key=lambda series: series.last_at)


def forget_old(session: Session) -> list[WrongTries]:
    """Ends every series that has been quiet for long enough.

    The global row stays, because an attempt may be waiting for it; its count starts again by
    itself.
    """
    _lock_row(session, EVERYONE)

    return _delete_addresses(session, Throttle.last_failure_at < utc_now() - FORGET_AFTER)


def reset_all(session: Session) -> list[WrongTries]:
    """Forgets every failure.

    Takes the global row first, like ``lock``, and so must be called before the credential is
    locked. That row is emptied rather than deleted: an attempt may be waiting for it.
    """
    everyone = _lock_row(session, EVERYONE)
    everyone.failures = 0
    everyone.blocked_until = utc_now()

    return _delete_addresses(session)
