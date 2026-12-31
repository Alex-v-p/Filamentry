"""Server-side sessions: only the hash of each cookie token is stored."""

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from filamentry.auth.contracts import SignedIn
from filamentry.auth.models import SignInSession
from filamentry.auth.secrets_hashing import hash_secret
from filamentry.core.clock import utc_now
from filamentry.core.settings import get_settings

# ASSUMPTION(session-lifetime): use renews a session for FILAMENTRY_SESSION_LIFETIME_S, but no
# session lives longer than this.
MAX_SESSION_AGE = timedelta(days=180)

# Renewing on every request would turn every read into a write.
RENEWAL_STEP = timedelta(hours=1)


@dataclass(frozen=True)
class ActiveSession:
    id: UUID
    started_at: datetime
    expires_at: datetime


def _idle_lifetime() -> timedelta:
    return timedelta(seconds=get_settings().session_lifetime_s)


def _expiry(created_at: datetime, seen_at: datetime) -> datetime:
    return min(seen_at + _idle_lifetime(), created_at + MAX_SESSION_AGE)


def start(session: Session) -> SignedIn:
    token = secrets.token_urlsafe(32)
    now = utc_now()
    expires_at = _expiry(now, now)

    session.add(
        SignInSession(
            token_hash=hash_secret(token),
            created_at=now,
            last_seen_at=now,
            expires_at=expires_at,
        )
    )

    return SignedIn(token=token, expires_at=expires_at)


def use(session: Session, token: str) -> ActiveSession | None:
    """The live session of this token, renewed. None when unknown, ended or expired."""
    now = utc_now()
    found = session.execute(
        select(SignInSession).where(
            SignInSession.token_hash == hash_secret(token), SignInSession.expires_at > now
        )
    ).scalar_one_or_none()

    if found is None:
        return None

    if now - found.last_seen_at < min(RENEWAL_STEP, _idle_lifetime() / 10):
        return ActiveSession(found.id, found.created_at, found.expires_at)

    # One conditional statement: another device may have ended this session since it was read.
    renewed_expiry = session.execute(
        update(SignInSession)
        .where(SignInSession.id == found.id, SignInSession.expires_at > now)
        .values(last_seen_at=now, expires_at=_expiry(found.created_at, now))
        .returning(SignInSession.expires_at)
    ).scalar_one_or_none()

    if renewed_expiry is None:
        return None

    return ActiveSession(found.id, found.created_at, renewed_expiry)


def count_others(session: Session, active: ActiveSession) -> int:
    """How many other devices are signed in."""
    others = select(func.count()).where(
        SignInSession.id != active.id, SignInSession.expires_at > utc_now()
    )

    return session.execute(others).scalar_one()


def end(session: Session, token: str) -> bool:
    """False when there was nothing left to end."""
    ended = session.execute(
        delete(SignInSession)
        .where(SignInSession.token_hash == hash_secret(token))
        .returning(SignInSession.id)
    ).scalar_one_or_none()

    return ended is not None


def end_all(session: Session) -> int:
    """Returns how many were still live. Expired ones stay stored until the clean-up job ran."""
    now = utc_now()
    expiries = session.scalars(delete(SignInSession).returning(SignInSession.expires_at)).all()

    return sum(expires_at > now for expires_at in expiries)


def delete_expired(session: Session) -> None:
    session.execute(delete(SignInSession).where(SignInSession.expires_at <= utc_now()))
