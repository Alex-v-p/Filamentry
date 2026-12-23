"""HTTP routes of the auth module. Thin: validation and calls to the service.

They open their own transaction, because a refused attempt must be committed before the error.
"""

import logging
from datetime import datetime

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from filamentry.auth import service, sessions, transport
from filamentry.auth.contracts import Attempt, Refused, SignedIn
from filamentry.auth.dependencies import (
    SESSION_COOKIE,
    require_csrf_token,
    require_owner,
    require_same_origin,
)
from filamentry.auth.schemas import (
    ChangePasswordRequest,
    SessionState,
    SessionStatus,
    SetupRequest,
    SignInRequest,
)
from filamentry.auth.secrets_hashing import csrf_token_for
from filamentry.core.correlation import current_correlation_id
from filamentry.core.database import unit_of_work
from filamentry.core.errors import (
    ConflictError,
    DomainError,
    InvalidInputError,
    Problem,
    TooManyRequestsError,
    problem_response,
)
from filamentry.core.settings import get_settings

logger = logging.getLogger(__name__)


def _never_cache(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/auth", tags=["auth"], dependencies=[Depends(_never_cache)])


def _require_sign_in_enabled() -> None:
    if not get_settings().auth_enabled:
        raise ConflictError("Sign-in is turned off on this installation.", code="auth_disabled")


def _require_usable_cookie(request: Request) -> None:
    """A readable error instead of a sign-in that silently loops."""
    if get_settings().session_cookie_secure and transport.is_plain_http(request):
        raise InvalidInputError(
            "You opened the app over http, so the browser would drop the sign-in. Open it over "
            "https, or set FILAMENTRY_SESSION_COOKIE_SECURE=false on a network you trust.",
            code="insecure_transport",
        )


def _answer(
    request: Request,
    state: SessionStatus,
    *,
    token: str | None = None,
    expires_at: datetime | None = None,
) -> SessionState:
    settings = get_settings()

    return SessionState(
        state=state,
        auth_enabled=settings.auth_enabled,
        expires_at=expires_at,
        csrf_token=csrf_token_for(token) if token else None,
        insecure_transport=(
            settings.auth_enabled
            and settings.session_cookie_secure
            and transport.is_plain_http(request)
        ),
        insecure_cookie=settings.auth_enabled and not settings.session_cookie_secure,
    )


def _set_cookie(response: Response, signed_in: SignedIn) -> None:
    # The cookie may outlive the session; the server decides when the session ends.
    response.set_cookie(
        SESSION_COOKIE,
        signed_in.token,
        max_age=int(sessions.MAX_SESSION_AGE.total_seconds()),
        path="/",
        secure=get_settings().session_cookie_secure,
        httponly=True,
        samesite="strict",
    )


def _clear_cookie(response: Response) -> None:
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        secure=get_settings().session_cookie_secure,
        httponly=True,
        samesite="strict",
    )


def _too_early(error: DomainError) -> JSONResponse:
    """Built here because the shared error handler cannot add the Retry-After header."""
    return problem_response(
        Problem(
            title=error.title,
            status=error.status,
            code=error.code,
            detail=error.detail,
            correlation_id=current_correlation_id(),
            context=error.context,
        ),
        headers={
            "Retry-After": str(error.context["retry_after_s"]),
            "Cache-Control": "no-store",
        },
    )


def _finish(request: Request, response: Response, attempt: Attempt) -> SessionState | JSONResponse:
    """Turns a committed attempt into the answer: the new session, or the refusal."""
    if isinstance(attempt, Refused):
        if isinstance(attempt.error, TooManyRequestsError):
            return _too_early(attempt.error)

        raise attempt.error

    _set_cookie(response, attempt)

    return _answer(
        request, SessionStatus.SIGNED_IN, token=attempt.token, expires_at=attempt.expires_at
    )


@router.get("/session")
def read_session(request: Request) -> SessionState:
    if not get_settings().auth_enabled:
        return _answer(request, SessionStatus.SIGNED_IN)

    token = request.cookies.get(SESSION_COOKIE)
    active = None
    new_code = None

    with unit_of_work() as session:
        password_is_set = service.has_password(session)

        if not password_is_set:
            new_code = service.ensure_setup_code(session)
        elif token:
            active = sessions.use(session, token)

    # Logged after the commit, so the printed code is one that works.
    if new_code:
        logger.warning("One-time setup code to choose the password: %s", new_code)

    if not password_is_set:
        return _answer(request, SessionStatus.SETUP_REQUIRED)

    if active is None:
        return _answer(request, SessionStatus.SIGNED_OUT)

    return _answer(request, SessionStatus.SIGNED_IN, token=token, expires_at=active.expires_at)


@router.post("/setup", response_model=SessionState, dependencies=[Depends(require_same_origin)])
def set_up(body: SetupRequest, request: Request, response: Response) -> SessionState | JSONResponse:
    _require_sign_in_enabled()
    _require_usable_cookie(request)

    with unit_of_work() as session:
        attempt = service.set_up(
            session,
            body.setup_token.get_secret_value(),
            body.password.get_secret_value(),
            transport.client_address(request),
        )

    return _finish(request, response, attempt)


@router.post("/sign-in", response_model=SessionState, dependencies=[Depends(require_same_origin)])
def sign_in(
    body: SignInRequest, request: Request, response: Response
) -> SessionState | JSONResponse:
    _require_sign_in_enabled()
    _require_usable_cookie(request)

    with unit_of_work() as session:
        attempt = service.sign_in(
            session,
            body.password.get_secret_value(),
            transport.client_address(request),
            replaces_token=request.cookies.get(SESSION_COOKIE),
        )

    return _finish(request, response, attempt)


@router.post("/sign-out", dependencies=[Depends(require_same_origin)])
def sign_out(request: Request, response: Response) -> SessionState:
    """Repeatable: signing out without a live session changes nothing."""
    _require_sign_in_enabled()
    token = request.cookies.get(SESSION_COOKIE)

    with unit_of_work() as session:
        if token and sessions.use(session, token):
            require_csrf_token(request, token)
            service.sign_out(session, token)

    _clear_cookie(response)

    return _answer(request, SessionStatus.SIGNED_OUT)


@router.post("/sign-out-everywhere", dependencies=[Depends(require_owner)])
def sign_out_everywhere(request: Request, response: Response) -> SessionState:
    _require_sign_in_enabled()

    with unit_of_work() as session:
        service.sign_out_everywhere(session)

    _clear_cookie(response)

    return _answer(request, SessionStatus.SIGNED_OUT)


@router.post("/change-password", response_model=SessionState, dependencies=[Depends(require_owner)])
def change_password(
    body: ChangePasswordRequest, request: Request, response: Response
) -> SessionState | JSONResponse:
    _require_sign_in_enabled()

    with unit_of_work() as session:
        attempt = service.change_password(
            session,
            body.current_password.get_secret_value(),
            body.new_password.get_secret_value(),
            transport.client_address(request),
        )

    return _finish(request, response, attempt)
