"""Request and response shapes of the auth routes."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field, SecretStr

from filamentry.auth.contracts import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH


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
    # The owner turned the Secure flag off; the app keeps saying so.
    insecure_cookie: bool = False


def _require_utf8(value: SecretStr) -> SecretStr:
    """JSON can carry half a surrogate pair, which cannot be hashed."""
    try:
        value.get_secret_value().encode()
    except UnicodeEncodeError:
        # "from None": the original error quotes the secret.
        raise ValueError("Contains a character that is not valid text") from None

    return value


Secret = Annotated[SecretStr, AfterValidator(_require_utf8)]


def _new_password() -> SecretStr:
    field: SecretStr = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)

    return field


class SetupRequest(BaseModel):
    setup_token: Secret = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)
    password: Secret = _new_password()


class SignInRequest(BaseModel):
    password: Secret = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)


class ChangePasswordRequest(BaseModel):
    current_password: Secret = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)
    new_password: Secret = _new_password()
