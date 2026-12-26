"""What the history says about signing in, in the words of docs/design/D9.md.

These entries link to nothing, and never hold a password, a code or an address.
"""

from datetime import datetime

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import APP, OWNER, ActivityEvent, ActivityOutcome, Actor
from filamentry.auth.throttle import WrongTries
from filamentry.core.correlation import correlation


def _record(
    session: Session,
    action: str,
    sentence: str,
    detail: str | None = None,
    *,
    actor: Actor = OWNER,
    outcome: ActivityOutcome = ActivityOutcome.SUCCEEDED,
    occurred_at: datetime | None = None,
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
            occurred_at=occurred_at,
        ),
    )


def signed_in(session: Session) -> None:
    _record(session, "auth.signed_in", "Signed in")


def signed_out(session: Session) -> None:
    _record(session, "auth.signed_out", "Signed out")


def signed_out_everywhere(session: Session) -> None:
    _record(session, "auth.signed_out", "Signed out every device")


def first_password_set(session: Session, *, library_is_empty: bool) -> None:
    # The library can have models already, when sign-in was turned off before. Setup has no choice
    # of demo data yet (D9.md, "Left out by build for now").
    detail = "With an empty library." if library_is_empty else None

    _record(session, "auth.password_set", "Set up Filamentry", detail)


def password_set_after_reset(session: Session) -> None:
    _record(session, "auth.password_set", "Chose a new password")


def password_changed(session: Session, other_devices: int) -> None:
    _record(
        session,
        "auth.password_set",
        "Changed the password",
        _other_devices_signed_out(other_devices),
    )


def _other_devices_signed_out(count: int) -> str | None:
    if count < 1:
        return None
    if count == 1:
        return "Your other device was signed out."

    return f"Your {count:,} other devices were signed out."


def password_reset(session: Session) -> None:
    _record(
        session,
        "auth.password_reset",
        "Reset the password",
        "By the command on the server. Every device was signed out.",
        actor=APP,
    )


def wrong_passwords(session: Session, series: WrongTries) -> None:
    """One entry for a whole series, with the time of its last try.

    Wrong setup codes and a wrong present password count, and read, the same. Nobody proved to be
    the owner, so the app is the actor.
    """
    passwords = "password" if series.count == 1 else "passwords"

    # A correlation of its own: it does not belong to the sign-in or the reset that ended it.
    with correlation():
        _record(
            session,
            "auth.failed",
            f"Refused {series.count:,} wrong {passwords}",
            actor=APP,
            outcome=ActivityOutcome.FAILED,
            occurred_at=series.last_at,
        )
