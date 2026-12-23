"""Tables owned by the auth module. No other module reads or writes them."""

from datetime import datetime

from sqlalchemy import CheckConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.database import Base, CreatedMixin, IdMixin

CREDENTIAL_ID = 1


class Credential(Base):
    """The one owner's password. A single row, which is also the lock for password changes."""

    __tablename__ = "auth_credential"
    __table_args__ = (CheckConstraint(f"id = {CREDENTIAL_ID}", name="single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    password_hash: Mapped[str | None]
    setup_code_hash: Mapped[str | None]
    password_set_at: Mapped[datetime | None]


class SignInSession(IdMixin, CreatedMixin, Base):
    __tablename__ = "auth_sessions"
    __table_args__ = (Index("ix_auth_sessions_expires_at", "expires_at"),)

    token_hash: Mapped[str] = mapped_column(unique=True)
    last_seen_at: Mapped[datetime]
    expires_at: Mapped[datetime]


class Throttle(Base):
    """Failed password or setup code attempts, of one client address or of all together."""

    __tablename__ = "auth_throttle"

    address: Mapped[str] = mapped_column(primary_key=True)
    failures: Mapped[int]
    blocked_until: Mapped[datetime]
    last_failure_at: Mapped[datetime]
