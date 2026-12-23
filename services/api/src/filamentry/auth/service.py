"""Password setup, sign-in and revocation. Every change writes its history event.

Functions that check a secret return ``Refused`` instead of raising, so the failure count and the
event are committed.
"""

import secrets

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    APP,
    OWNER,
    ActivityEvent,
    ActivityFilter,
    ActivityOutcome,
    Actor,
)
from filamentry.auth import sessions, throttle
from filamentry.auth.contracts import Attempt, Refused
from filamentry.auth.models import CREDENTIAL_ID, Credential
from filamentry.auth.secrets_hashing import (
    hash_password,
    hash_secret,
    needs_rehash,
    password_matches,
    same_text,
)
from filamentry.core.clock import utc_now
from filamentry.core.errors import (
    ConflictError,
    FieldProblem,
    InvalidInputError,
    NotSignedInError,
    TooManyRequestsError,
)
from filamentry.core.settings import get_settings


def has_password(session: Session) -> bool:
    password_hash = session.execute(select(Credential.password_hash)).scalar_one_or_none()

    return password_hash is not None


def _lock_credential(session: Session) -> Credential:
    """Creates the row on first use. The lock gives racing setups and changes one winner."""
    session.execute(
        insert(Credential)
        .values(id=CREDENTIAL_ID)
        .on_conflict_do_nothing(index_elements=[Credential.id])
    )

    return session.execute(
        select(Credential).where(Credential.id == CREDENTIAL_ID).with_for_update()
    ).scalar_one()


def _configured_setup_code() -> str | None:
    configured = get_settings().auth_setup_token

    return configured.get_secret_value() if configured else None


def _new_setup_code(credential: Credential) -> str:
    code = secrets.token_urlsafe(12)
    credential.setup_code_hash = hash_secret(code)

    return code


def ensure_setup_code(session: Session) -> str | None:
    """Creates the one-time code when one is needed.

    Returns it only when this call created it, for the caller to log after the commit. Only the
    hash is stored, so restarts and several processes agree on the same code.
    """
    if _configured_setup_code() is not None:
        return None

    stored = session.execute(
        select(Credential.password_hash, Credential.setup_code_hash)
    ).one_or_none()

    if stored is not None and (stored.password_hash or stored.setup_code_hash):
        return None

    credential = _lock_credential(session)

    if credential.password_hash or credential.setup_code_hash:
        return None

    return _new_setup_code(credential)


def _setup_code_matches(credential: Credential, given: str) -> bool:
    configured = _configured_setup_code()
    expected_hash = hash_secret(configured) if configured else credential.setup_code_hash

    return expected_hash is not None and same_text(expected_hash, hash_secret(given.strip()))


# The words are those of docs/design/D9.md, "What is written down". They link to nothing, and never
# hold a password, a code or an address.


def _record(
    session: Session,
    action: str,
    sentence: str,
    detail: str | None = None,
    *,
    actor: Actor = OWNER,
    outcome: ActivityOutcome = ActivityOutcome.SUCCEEDED,
) -> None:
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type="account",
            target_id=None,
            sentence=sentence,
            detail=detail,
            outcome=outcome,
        ),
    )


def _refuse_if_waiting(counters: throttle.Counters) -> Refused | None:
    """An attempt made too early is not checked and does not add to the delay."""
    wait_s = throttle.seconds_to_wait(counters)

    if wait_s == 0:
        return None

    return Refused(
        TooManyRequestsError(
            f"Too many wrong attempts. Try again in {wait_s} seconds.",
            context={"retry_after_s": wait_s},
        )
    )


def _count_failure(session: Session, counters: throttle.Counters) -> None:
    """A wrong setup code or present password counts, and reads, like a wrong password."""
    throttle.count_failure(counters)

    # Nobody proved to be the owner, so the app is the actor. The delay limits how often.
    # ASSUMPTION(wrong-password-series): one entry per attempt. D9 wants one per series, which only
    # can be written when the series has ended.
    _record(
        session,
        "auth.failed",
        "Refused 1 wrong password",
        actor=APP,
        outcome=ActivityOutcome.FAILED,
    )


def _was_reset(session: Session) -> bool:
    """Only the history still knows it: a reset leaves the installation without a password."""
    _, resets = activity.list_events(
        session, ActivityFilter(actions=("auth.password_reset",)), limit=1
    )

    return resets > 0


def set_up(session: Session, setup_code: str, password: str, address: str) -> Attempt:
    counters = throttle.lock(session, address)

    if waiting := _refuse_if_waiting(counters):
        return waiting

    credential = _lock_credential(session)

    if credential.password_hash is not None:
        return Refused(
            ConflictError("A password is already set. Sign in instead.", code="already_set_up")
        )

    if not _setup_code_matches(credential, setup_code):
        _count_failure(session, counters)

        return Refused(
            InvalidInputError(
                "That setup code is not right. Look for it in the log of the API.",
                code="wrong_setup_code",
                errors=[FieldProblem(field="setup_token", message="Wrong setup code")],
            )
        )

    credential.password_hash = hash_password(password)
    credential.password_set_at = utc_now()
    credential.setup_code_hash = None
    throttle.forget_address(session, counters)

    _record(
        session,
        "auth.password_set",
        "Chose a new password" if _was_reset(session) else "Set up Filamentry",
    )
    _record(session, "auth.signed_in", "Signed in")

    return sessions.start(session)


def sign_in(
    session: Session, password: str, address: str, replaces_token: str | None = None
) -> Attempt:
    counters = throttle.lock(session, address)

    if waiting := _refuse_if_waiting(counters):
        return waiting

    # Locked, so a sign-in cannot slip in with the old password while it is being changed.
    credential = _lock_credential(session)

    if credential.password_hash is None:
        return Refused(ConflictError("Choose a password first.", code="setup_required"))

    if not password_matches(credential.password_hash, password):
        _count_failure(session, counters)

        return Refused(NotSignedInError("That password is not right.", code="wrong_password"))

    if needs_rehash(credential.password_hash):
        credential.password_hash = hash_password(password)

    throttle.forget_address(session, counters)

    if replaces_token:
        sessions.end(session, replaces_token)

    _record(session, "auth.signed_in", "Signed in")

    return sessions.start(session)


def sign_out(session: Session, token: str) -> None:
    if sessions.end(session, token):
        _record(session, "auth.signed_out", "Signed out")


def sign_out_everywhere(session: Session) -> None:
    if sessions.end_all(session):
        _record(session, "auth.signed_out", "Signed out every device")


def change_password(
    session: Session, current_password: str, new_password: str, address: str
) -> Attempt:
    """Ends every session and starts a new one for the caller."""
    counters = throttle.lock(session, address)

    if waiting := _refuse_if_waiting(counters):
        return waiting

    credential = _lock_credential(session)

    if credential.password_hash is None:
        return Refused(ConflictError("Choose a password first.", code="setup_required"))

    if not password_matches(credential.password_hash, current_password):
        _count_failure(session, counters)

        # Not a 401: the caller is still signed in.
        return Refused(
            InvalidInputError(
                "The current password is not right.",
                code="wrong_password",
                errors=[FieldProblem(field="current_password", message="Wrong password")],
            )
        )

    credential.password_hash = hash_password(new_password)
    credential.password_set_at = utc_now()
    throttle.forget_address(session, counters)

    # One of them is the device that asked.
    other_devices = sessions.end_all(session) - 1
    _record(
        session,
        "auth.password_set",
        "Changed the password",
        _other_devices_signed_out(other_devices),
    )

    return sessions.start(session)


def _other_devices_signed_out(count: int) -> str | None:
    if count < 1:
        return None
    if count == 1:
        return "Your other device was signed out."

    return f"Your {count:,} other devices were signed out."


def reset_password(session: Session) -> str | None:
    """Clears the password and ends every session.

    Returns the new setup code, or None when FILAMENTRY_AUTH_SETUP_TOKEN fixes it.
    """
    # Throttle before credential, the order of every attempt; the other way round deadlocks.
    throttle.reset_all(session)

    credential = _lock_credential(session)
    credential.password_hash = None
    credential.password_set_at = None
    credential.setup_code_hash = None

    sessions.end_all(session)
    _record(
        session,
        "auth.password_reset",
        "Reset the password",
        "By the command on the server. Every device was signed out.",
        actor=APP,
    )

    if _configured_setup_code() is not None:
        return None

    return _new_setup_code(credential)
