"""HTTP routes of the auth module. Thin: validation and calls to the service.

A refused attempt is answered, not raised: raising would roll back its count of wrong passwords.
"""

import logging
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from filamentry.auth import service, sessions, setup_keys, transport
from filamentry.auth.contracts import Attempt, Refused, SignedIn
from filamentry.auth.dependencies import (
    SESSION_COOKIE,
    require_csrf_token,
    require_owner,
    require_same_origin,
)
from filamentry.auth.schemas import (
    ChangePasswordRequest,
    PasswordChanged,
    SessionState,
    SetupOutcome,
    SetupRequest,
    SignInRequest,
)
from filamentry.auth.session_state import state_with_token, state_without_sign_in
from filamentry.auth.setup_code_log import SETUP_CODE_MESSAGE
from filamentry.core.correlation import current_correlation_id
from filamentry.core.database import SessionDep, unit_of_work
from filamentry.core.errors import (
    ConflictError,
    DomainError,
    InvalidInputError,
    Problem,
    TooManyRequestsError,
    problem_response,
)
from filamentry.core.idempotency import KEY_LIMITS, IdempotencyKey, change_once, keep_refusal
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


class _AttemptRefusedError(Exception):
    """Ends ``change_once`` without a save. Caught in the route, so the transaction commits."""

    def __init__(self, error: DomainError) -> None:
        super().__init__(error.code)
        self.error = error


def _attempt_once(
    session: Session, scope: str, key: str, attempt: Callable[[], Attempt]
) -> SignedIn | None:
    """Makes the attempt, or returns None when it already succeeded under this key.

    A key never signs anybody in, so a repeat gets no session. Nothing of the request is stored with
    the key, also not a hash of it: a repeat with another password gets the result of the first.
    """
    signed_in: SignedIn | None = None

    def change() -> None:
        nonlocal signed_in
        outcome = attempt()

        if isinstance(outcome, Refused):
            raise _AttemptRefusedError(outcome.error)

        signed_in = outcome

    change_once(session, scope=scope, key=key, request={}, operation=change)

    return signed_in


def _problem(error: DomainError) -> Problem:
    return Problem(
        title=error.title,
        status=error.status,
        code=error.code,
        detail=error.detail,
        correlation_id=current_correlation_id(),
        errors=error.errors,
        context=error.context,
    )


def _refusal(problem: Problem) -> JSONResponse:
    headers = {"Cache-Control": "no-store"}

    if "retry_after_s" in problem.context:
        headers["Retry-After"] = str(problem.context["retry_after_s"])

    return problem_response(problem, headers=headers)


# Checked before the key of a request is read, so these refusals say nothing about the key.
BEFORE_SIGN_IN = [
    Depends(require_same_origin),
    Depends(_require_sign_in_enabled),
    Depends(_require_usable_cookie),
]


@router.get("/session")
def read_session(request: Request) -> SessionState:
    if not get_settings().auth_enabled:
        return state_without_sign_in(request)

    with unit_of_work() as session:
        new_code = service.ensure_setup_code(session)
        state = state_with_token(session, request, request.cookies.get(SESSION_COOKIE))

    # Logged after the commit, so the printed code is one that works.
    if new_code:
        logger.warning(SETUP_CODE_MESSAGE, new_code)

    return state


@router.post("/setup", response_model=SessionState, dependencies=BEFORE_SIGN_IN)
def set_up(
    body: SetupRequest,
    request: Request,
    response: Response,
    session: SessionDep,
    key: IdempotencyKey,
) -> SessionState | JSONResponse:
    """Saves the first password, or the one after a reset, and signs in.

    A repeat of a finished setup is answered with the state of this browser: signed out, unless it
    got the first answer.
    """

    def attempt() -> Attempt:
        return service.set_up(
            session,
            body.setup_token.get_secret_value(),
            body.password.get_secret_value(),
            transport.client_address(request),
            start_with=body.start_with,
        )

    try:
        signed_in = _attempt_once(session, setup_keys.SETUP_SCOPE, key, attempt)
    except _AttemptRefusedError as refused:
        return _refusal(_kept_setup_problem(session, key, refused.error))

    if signed_in is None:
        return state_with_token(session, request, request.cookies.get(SESSION_COOKIE))

    _set_cookie(response, signed_in)

    return state_with_token(session, request, signed_in.token)


def _kept_setup_problem(session: Session, key: str, error: DomainError) -> Problem:
    problem = _problem(error)

    if isinstance(error, TooManyRequestsError):
        return problem

    # True for this key as long as there is a password. Not stored: anybody can cause it, any
    # number of times.
    if error.code == service.ALREADY_SET_UP:
        return problem.model_copy(update={"about_key": True})

    return setup_keys.keep_setup_refusal(session, key, problem)


@router.post("/setup/{key}/outcome", dependencies=BEFORE_SIGN_IN)
def look_up_setup(session: SessionDep, key: Annotated[str, Path(**KEY_LIMITS)]) -> SetupOutcome:
    """For a setup that got no answer. Needs no session, and never gives one."""
    outcome = setup_keys.look_up_setup(session, key)

    return SetupOutcome(state=outcome.state, problem=outcome.problem)


@router.post("/sign-in", response_model=SessionState, dependencies=BEFORE_SIGN_IN)
def sign_in(
    body: SignInRequest, request: Request, response: Response, session: SessionDep
) -> SessionState | JSONResponse:
    attempt = service.sign_in(
        session,
        body.password.get_secret_value(),
        transport.client_address(request),
        replaces_token=request.cookies.get(SESSION_COOKIE),
    )

    if isinstance(attempt, Refused):
        return _refusal(_problem(attempt.error))

    _set_cookie(response, attempt)

    return state_with_token(session, request, attempt.token)


@router.post("/sign-out", dependencies=[Depends(require_same_origin)])
def sign_out(request: Request, response: Response) -> SessionState:
    """Repeatable: signing out without a live session changes nothing."""
    _require_sign_in_enabled()
    token = request.cookies.get(SESSION_COOKIE)

    with unit_of_work() as session:
        if token and sessions.use(session, token):
            require_csrf_token(request, token)
            service.sign_out(session, token)

        state = state_with_token(session, request, None)

    _clear_cookie(response)

    return state


@router.post("/sign-out-everywhere", dependencies=[Depends(require_owner)])
def sign_out_everywhere(request: Request, response: Response) -> SessionState:
    _require_sign_in_enabled()

    with unit_of_work() as session:
        service.sign_out_everywhere(session)
        state = state_with_token(session, request, None)

    _clear_cookie(response)

    return state


@router.post(
    "/change-password",
    response_model=PasswordChanged,
    dependencies=[Depends(require_owner), Depends(_require_sign_in_enabled)],
)
def change_password(
    body: ChangePasswordRequest,
    request: Request,
    response: Response,
    session: SessionDep,
    key: IdempotencyKey,
) -> PasswordChanged | JSONResponse:
    """Ends every session and starts a new one for this device.

    The outcome stays with the key after the session that asked has ended, for the look-up of
    ``/system/saves``.
    """

    def attempt() -> Attempt:
        return service.change_password(
            session,
            body.current_password.get_secret_value(),
            body.new_password.get_secret_value(),
            transport.client_address(request),
            replaces_token=request.cookies.get(SESSION_COOKIE),
        )

    try:
        signed_in = _attempt_once(session, "auth.change_password", key, attempt)
    except _AttemptRefusedError as refused:
        problem = _problem(refused.error)

        if not isinstance(refused.error, TooManyRequestsError):
            problem = keep_refusal(session, key, problem)

        return _refusal(problem)

    if signed_in is None:
        state = state_with_token(session, request, request.cookies.get(SESSION_COOKIE))

        return PasswordChanged(**state.model_dump())

    _set_cookie(response, signed_in)
    state = state_with_token(session, request, signed_in.token)

    return PasswordChanged(**state.model_dump(), sessions_ended=signed_in.sessions_ended)
