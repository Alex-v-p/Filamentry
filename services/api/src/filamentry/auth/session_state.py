"""What the pages are told about signing in, also before anybody signed in."""

from typing import Any

from fastapi import Request
from sqlalchemy.orm import Session

from filamentry.auth import service, sessions, transport
from filamentry.auth.contracts import SetupReason
from filamentry.auth.https_address import known_https_address
from filamentry.auth.schemas import SessionState, SessionStatus
from filamentry.auth.secrets_hashing import csrf_token_for
from filamentry.auth.start_choice import is_demo_offered
from filamentry.core.settings import get_settings


def _installation(request: Request) -> dict[str, Any]:
    settings = get_settings()

    return {
        "auth_enabled": settings.auth_enabled,
        "insecure_transport": (
            settings.auth_enabled
            and settings.session_cookie_secure
            and transport.is_plain_http(request)
        ),
        "insecure_cookie": (
            settings.auth_enabled
            and not settings.session_cookie_secure
            and not transport.is_loopback(request)
        ),
        "https_address": known_https_address(),
    }


def state_without_sign_in(request: Request) -> SessionState:
    """For an installation with sign-in turned off: everybody is the owner."""
    return SessionState(state=SessionStatus.SIGNED_IN, **_installation(request))


def state_with_token(session: Session, request: Request, token: str | None) -> SessionState:
    """``token`` is that of the cookie, or of the session that was just started."""
    needed = service.setup_needed(session)

    if needed is not None:
        return SessionState(
            state=SessionStatus.SETUP_REQUIRED,
            setup_reason=needed.reason,
            setup_code_kind=needed.code_kind,
            demo_offered=needed.reason is SetupReason.FIRST and is_demo_offered(session),
            **_installation(request),
        )

    active = sessions.use(session, token) if token else None

    if token is None or active is None:
        return SessionState(
            state=SessionStatus.SIGNED_OUT,
            restored_from=service.restored_from(session),
            **_installation(request),
        )

    return SessionState(
        state=SessionStatus.SIGNED_IN,
        expires_at=active.expires_at,
        csrf_token=csrf_token_for(token),
        signed_in_since=active.started_at,
        other_sessions=sessions.count_others(session, active),
        **_installation(request),
    )
