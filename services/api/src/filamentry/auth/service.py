"""Password setup, sign-in and revocation. Every change writes its history event.

Functions that check a secret return ``Refused`` instead of raising, so the failure count and the
event are committed.
"""

import secrets
from dataclasses import replace
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.auth import history, sessions, start_choice, throttle
from filamentry.auth.contracts import (
    Attempt,
    Refused,
    SetupCodeKind,
    SetupNeeded,
    SetupReason,
)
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
from filamentry.library import service as library

ALREADY_SET_UP = "already_set_up"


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

    # Spaces around a typed code are ignored, so those around this one are too.
    return (configured.get_secret_value().strip() or None) if configured else None


def _new_setup_code(credential: Credential, source: SetupCodeKind) -> str:
    code = secrets.token_urlsafe(12)
    credential.setup_code_hash = hash_secret(code)
    credential.setup_code_source = source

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

    return _new_setup_code(credential, SetupCodeKind.LOG)


def _setup_needed(credential: Credential | None) -> SetupNeeded:
    was_reset = credential is not None and credential.reset_at is not None
    code_kind = SetupCodeKind.LOG

    if _configured_setup_code() is not None:
        code_kind = SetupCodeKind.FIXED
    elif credential is not None and credential.setup_code_source is not None:
        code_kind = SetupCodeKind(credential.setup_code_source)

    return SetupNeeded(
        reason=SetupReason.RESET if was_reset else SetupReason.FIRST, code_kind=code_kind
    )


def setup_needed(session: Session) -> SetupNeeded | None:
    """What the setup page has to explain, or None once a password is set."""
    credential = session.get(Credential, CREDENTIAL_ID)

    if credential is not None and credential.password_hash is not None:
        return None

    return _setup_needed(credential)


def _setup_code_matches(credential: Credential, given: str) -> bool:
    configured = _configured_setup_code()
    expected_hash = hash_secret(configured) if configured else credential.setup_code_hash

    return expected_hash is not None and same_text(expected_hash, hash_secret(given.strip()))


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
    if ended := throttle.count_failure(counters):
        history.wrong_passwords(session, ended)


def _forget_failures(session: Session, counters: throttle.Counters) -> None:
    if ended := throttle.forget_address(session, counters):
        history.wrong_passwords(session, ended)


def end_quiet_series(session: Session) -> None:
    """Writes down the wrong passwords of every address that stopped trying a while ago."""
    for ended in throttle.forget_old(session):
        history.wrong_passwords(session, ended)


WHERE_THE_CODE_IS = {
    SetupCodeKind.LOG: "look in the server log. It works once.",
    SetupCodeKind.RESET: "run the reset command again. It works once.",
    SetupCodeKind.FIXED: "look in your installation settings.",
}


def set_up(
    session: Session,
    setup_code: str,
    password: str,
    address: str,
    start_with: start_choice.StartWith = start_choice.StartWith.EMPTY,
) -> Attempt:
    counters = throttle.lock(session, address)

    if waiting := _refuse_if_waiting(counters):
        return waiting

    credential = _lock_credential(session)

    if credential.password_hash is not None:
        return Refused(
            ConflictError("A password is already set. Sign in instead.", code=ALREADY_SET_UP)
        )

    if not _setup_code_matches(credential, setup_code):
        _count_failure(session, counters)
        where = WHERE_THE_CODE_IS[_setup_needed(credential).code_kind]

        return Refused(
            InvalidInputError(
                f"This code isn't right. Check the capitals, or {where}",
                code="wrong_setup_code",
                errors=[FieldProblem(field="setup_token", message="Wrong setup code")],
            )
        )

    was_reset = credential.reset_at is not None

    credential.password_hash = hash_password(password)
    credential.password_set_at = utc_now()
    credential.setup_code_hash = None
    credential.setup_code_source = None
    credential.reset_at = None
    credential.restored_from_at = None
    _forget_failures(session, counters)

    if was_reset:
        history.password_set_after_reset(session)
    else:
        library_is_empty = library.is_empty(session)
        with_demo_data = start_choice.start(session, start_with)
        history.first_password_set(
            session, library_is_empty=library_is_empty, with_demo_data=with_demo_data
        )

    history.signed_in(session)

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

    credential.restored_from_at = None
    _forget_failures(session, counters)

    if replaces_token:
        sessions.end(session, replaces_token)

    history.signed_in(session)

    return sessions.start(session)


def sign_out(session: Session, token: str) -> None:
    if sessions.end(session, token):
        history.signed_out(session)


def sign_out_everywhere(session: Session) -> None:
    if sessions.end_all(session):
        history.signed_out_everywhere(session)


def change_password(
    session: Session,
    current_password: str,
    new_password: str,
    address: str,
    replaces_token: str | None = None,
) -> Attempt:
    """Ends every session and starts a new one for the caller, whose own is ``replaces_token``."""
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
    _forget_failures(session, counters)

    # First the caller's own session, so that only other devices are left to count. It can be gone
    # already: another tab signed out just now.
    if replaces_token:
        sessions.end(session, replaces_token)

    other_devices = sessions.end_all(session)
    history.password_changed(session, other_devices)

    return replace(sessions.start(session), sessions_ended=other_devices)


def reset_password(session: Session) -> str | None:
    """Clears the password and ends every session.

    Returns the new setup code, or None when FILAMENTRY_AUTH_SETUP_TOKEN fixes it.
    """
    # Throttle before credential, the order of every attempt; the other way round deadlocks.
    for ended in throttle.reset_all(session):
        history.wrong_passwords(session, ended)

    credential = _lock_credential(session)

    # Without a password there was nothing to take away: that stays a first setup.
    if credential.password_hash is not None:
        credential.reset_at = utc_now()

    credential.password_hash = None
    credential.password_set_at = None
    credential.setup_code_hash = None
    credential.setup_code_source = None

    sessions.end_all(session)
    history.password_reset(session)

    if _configured_setup_code() is not None:
        return None

    return _new_setup_code(credential, SetupCodeKind.RESET)


def note_restore(session: Session, backup_at: datetime) -> None:
    """After a backup was put back: ends every session, and tells so until somebody signs in.

    For the restore itself, which also writes the entry in the history. No route calls this.
    """
    credential = _lock_credential(session)
    credential.restored_from_at = backup_at

    sessions.end_all(session)


def restored_from(session: Session) -> datetime | None:
    """The time of the backup that was put back, until somebody signs in."""
    return session.execute(select(Credential.restored_from_at)).scalar_one_or_none()
