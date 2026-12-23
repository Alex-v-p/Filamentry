"""Growing delay after failed attempts, per client address and over all of them together.

Never a lockout: the only user must always get back in.
"""

import math
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import delete, select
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


def _count(entry: Throttle, limit: Limit) -> None:
    now = utc_now()

    if now - entry.last_failure_at > FORGET_AFTER:
        entry.failures = 0

    entry.failures += 1
    entry.last_failure_at = now
    entry.blocked_until = now + delay_after(entry.failures, limit)


def count_failure(counters: Counters) -> None:
    _count(counters.address, PER_ADDRESS)
    _count(counters.everyone, GLOBAL)


def forget_address(session: Session, counters: Counters) -> None:
    """After a success. The global count stays: it says nothing about this address."""
    session.delete(counters.address)


def delete_old(session: Session) -> None:
    session.execute(delete(Throttle).where(Throttle.last_failure_at < utc_now() - FORGET_AFTER))


def reset_all(session: Session) -> None:
    """Forgets every failure.

    Takes the global row first, like ``lock``, and so must be called before the credential is
    locked. That row is emptied rather than deleted: an attempt may be waiting for it.
    """
    everyone = _lock_row(session, EVERYONE)
    everyone.failures = 0
    everyone.blocked_until = utc_now()

    session.execute(delete(Throttle).where(Throttle.address != EVERYONE))
