"""The session check used by every protected route."""

from typing import Annotated

from fastapi import Depends, Request

from filamentry.activity.contracts import OWNER, Actor
from filamentry.auth import sessions, transport
from filamentry.auth.secrets_hashing import csrf_token_for, same_text
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ForbiddenError, NotSignedInError
from filamentry.core.settings import get_settings

SESSION_COOKIE = "filamentry_session"
CSRF_HEADER = "x-csrf-token"


def require_same_origin(request: Request) -> None:
    """Refuses changes another site could have caused, also before sign-in."""
    if request.method in transport.SAFE_METHODS:
        return

    # Without sign-in, scripts without browser headers stay welcome.
    if transport.is_cross_origin(request, require_proof=get_settings().auth_enabled):
        raise ForbiddenError(
            "This change did not come from the app itself. If you use a proxy, it must pass the "
            "original Host header on.",
            code="cross_origin",
        )


def require_csrf_token(request: Request, session_token: str) -> None:
    if not same_text(request.headers.get(CSRF_HEADER, ""), csrf_token_for(session_token)):
        raise ForbiddenError("Reload the page and try again.", code="csrf_failed")


def require_owner(request: Request) -> Actor:
    """Returns the owner, or refuses the request."""
    if not get_settings().auth_enabled:
        require_same_origin(request)

        return OWNER

    token = request.cookies.get(SESSION_COOKIE)

    if not token:
        raise NotSignedInError("Sign in to continue.")

    # Its own transaction: the renewal stays even when the request itself fails.
    with unit_of_work() as session:
        active = sessions.use(session, token)

    if active is None:
        raise NotSignedInError("Your session ended. Sign in again.")

    if request.method not in transport.SAFE_METHODS:
        require_same_origin(request)
        require_csrf_token(request, token)

    return OWNER


OwnerDep = Annotated[Actor, Depends(require_owner)]
