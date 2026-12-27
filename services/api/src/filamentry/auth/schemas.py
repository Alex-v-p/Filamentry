"""Request and response shapes of the auth routes."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import AfterValidator, BaseModel, SecretStr
from pydantic_core import PydanticCustomError

from filamentry.auth.contracts import (
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
    SetupCodeKind,
    SetupReason,
)
from filamentry.auth.passwords import (
    RAW_MAX_LENGTH,
    PasswordTooLongError,
    normalised_password,
)
from filamentry.auth.start_choice import StartWith
from filamentry.core.errors import Problem
from filamentry.core.idempotency import SaveState


class SessionStatus(StrEnum):
    SETUP_REQUIRED = "setup_required"
    SIGNED_OUT = "signed_out"
    SIGNED_IN = "signed_in"


class SessionState(BaseModel):
    state: SessionStatus
    auth_enabled: bool
    expires_at: datetime | None = None
    csrf_token: str | None = None
    # The page is on plain HTTP but the cookie is Secure: signing in cannot work here.
    insecure_transport: bool = False
    # The owner turned the Secure flag off; the app keeps saying so, except on the server itself.
    insecure_cookie: bool = False
    # Where the app can be opened safely, when that was set at installation.
    https_address: str | None = None

    # Only while setup is required.
    setup_reason: SetupReason | None = None
    setup_code_kind: SetupCodeKind | None = None
    # Only at the first setup: whether it can start with the demo data.
    demo_offered: bool = False

    # Only while signed out: the time of the backup that was put back, until somebody signs in.
    restored_from: datetime | None = None

    # Only while signed in: the start of this session, and how many other devices are signed in.
    signed_in_since: datetime | None = None
    other_sessions: int | None = None


class PasswordChanged(SessionState):
    # How many other devices were signed out. Null in the answer to a repeat, which changed nothing.
    sessions_ended: int | None = None


class SetupOutcome(BaseModel):
    """What happened to one try to finish setup. ``problem`` belongs to refused."""

    state: SaveState
    problem: Problem | None = None


# These messages never hold what was typed: the original error of a validator could quote it.


def _require_utf8(text: str) -> None:
    """JSON can carry half a surrogate pair, which cannot be hashed."""
    try:
        text.encode()
    except UnicodeEncodeError:
        raise PydanticCustomError(
            "not_text", "Contains a character that is not valid text"
        ) from None


def _password(value: SecretStr) -> SecretStr:
    """Normalised first, then counted."""
    raw = value.get_secret_value()
    _require_utf8(raw)

    try:
        password = normalised_password(raw)
    except PasswordTooLongError:
        raise PydanticCustomError(
            "password_too_long",
            "Use at most {limit} characters.",
            {"limit": PASSWORD_MAX_LENGTH},
        ) from None

    if len(password) > PASSWORD_MAX_LENGTH:
        raise PydanticCustomError(
            "password_too_long",
            "Use at most {limit} characters. This one has {length}.",
            {"limit": PASSWORD_MAX_LENGTH, "length": len(password)},
        )

    if not password:
        raise PydanticCustomError("password_missing", "Fill in the password.")

    return SecretStr(password)


def _new_password(value: SecretStr) -> SecretStr:
    password = _password(value)

    if len(password.get_secret_value()) < PASSWORD_MIN_LENGTH:
        raise PydanticCustomError(
            "password_too_short",
            "Use at least {limit} characters.",
            {"limit": PASSWORD_MIN_LENGTH},
        )

    return password


def _setup_code(value: SecretStr) -> SecretStr:
    raw = value.get_secret_value()

    if len(raw) > RAW_MAX_LENGTH:
        raise PydanticCustomError(
            "setup_code_too_long",
            "Use at most {limit} characters.",
            {"limit": RAW_MAX_LENGTH},
        )

    code = raw.strip()
    _require_utf8(code)

    if not code:
        raise PydanticCustomError("setup_code_missing", "Fill in the setup code.")

    return SecretStr(code)


Password = Annotated[SecretStr, AfterValidator(_password)]
NewPassword = Annotated[SecretStr, AfterValidator(_new_password)]
# A code that was fixed at installation can be long; the limit only stops absurd input.
SetupCode = Annotated[SecretStr, AfterValidator(_setup_code)]


class SetupRequest(BaseModel):
    setup_token: SetupCode
    password: NewPassword
    # Counts at the first setup only: a reset never changes what is in the library.
    start_with: StartWith = StartWith.EMPTY


class SignInRequest(BaseModel):
    password: Password


class ChangePasswordRequest(BaseModel):
    current_password: Password
    new_password: NewPassword
