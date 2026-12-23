"""Values the auth module hands to its routes."""

from dataclasses import dataclass
from datetime import datetime

from filamentry.core.errors import DomainError

PASSWORD_MIN_LENGTH = 10
PASSWORD_MAX_LENGTH = 200


@dataclass(frozen=True)
class SignedIn:
    """A new session. ``token`` goes into the cookie and is stored nowhere else."""

    token: str
    expires_at: datetime


@dataclass(frozen=True)
class Refused:
    """A refused attempt, returned instead of raised.

    Raising inside the transaction would roll back the failure count and its history event. The
    caller commits first and raises ``error`` afterwards.
    """

    error: DomainError


type Attempt = SignedIn | Refused
