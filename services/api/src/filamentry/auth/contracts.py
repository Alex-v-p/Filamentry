"""Values the auth module hands to its routes."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from filamentry.core.errors import DomainError

# Counted in codepoints, after normalising (``passwords.py``).
PASSWORD_MIN_LENGTH = 10
PASSWORD_MAX_LENGTH = 200


class SetupReason(StrEnum):
    """Why a password has to be chosen."""

    # No password was ever saved, also when the reset command ran before that.
    FIRST = "first"
    RESET = "reset"


class SetupCodeKind(StrEnum):
    """Where the owner finds the setup code."""

    LOG = "log"
    RESET = "reset"
    # Set at installation, in FILAMENTRY_AUTH_SETUP_TOKEN.
    FIXED = "fixed"


@dataclass(frozen=True)
class SetupNeeded:
    reason: SetupReason
    code_kind: SetupCodeKind


@dataclass(frozen=True)
class SignedIn:
    """A new session. ``token`` goes into the cookie and is stored nowhere else.

    ``sessions_ended`` is how many other devices a new password signed out.
    """

    token: str
    expires_at: datetime
    sessions_ended: int = 0


@dataclass(frozen=True)
class Refused:
    """A refused attempt, returned instead of raised.

    Raising inside the transaction would roll back the failure count and its history event. The
    caller commits first and raises ``error`` afterwards.
    """

    error: DomainError


type Attempt = SignedIn | Refused
