"""What the history says about signing in, in the words of D9 and without any secret."""

from datetime import timedelta

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEntry, ActivityFilter, ActivityOutcome
from filamentry.auth import service
from filamentry.auth.contracts import SignedIn
from filamentry.auth.models import SignInSession
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.settings import get_settings
from tests.test_activity_sentences_support import check_entry, the_entry

pytestmark = pytest.mark.postgres

SETUP_CODE = "synthetic-setup-code"
PASSWORD = "synthetic-password"
NEW_PASSWORD = "another-synthetic-password"
ADDRESS = "192.0.2.7"


@pytest.fixture(autouse=True)
def fixed_setup_code(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FILAMENTRY_AUTH_SETUP_TOKEN", SETUP_CODE)
    get_settings.cache_clear()


def _set_up(session: Session, password: str = PASSWORD) -> SignedIn:
    signed_in = service.set_up(session, SETUP_CODE, password, ADDRESS)
    assert isinstance(signed_in, SignedIn)

    return signed_in


def _add_expired_session(session: Session) -> None:
    """Stays stored until the clean-up job runs, but is no device that is signed in."""
    now = utc_now()
    session.add(
        SignInSession(
            token_hash="synthetic-expired-session",
            created_at=now - timedelta(days=2),
            last_seen_at=now - timedelta(days=2),
            expires_at=now - timedelta(days=1),
        )
    )


def _entries(session: Session) -> list[ActivityEntry]:
    """Oldest first."""
    entries, _ = activity.list_events(session, ActivityFilter(), limit=50)

    return entries[::-1]


def _last_password_entry(session: Session) -> ActivityEntry:
    entries, _ = activity.list_events(
        session, ActivityFilter(actions=("auth.password_set",)), limit=1
    )

    return entries[0]


def test_the_first_password_and_the_one_after_a_reset_read_differently(session: Session) -> None:
    _set_up(session)
    check_entry(_last_password_entry(session), reads="Set up Filamentry")

    service.reset_password(session)
    check_entry(
        the_entry(session, "auth.password_reset"),
        reads="Reset the password",
        under="By the command on the server. Every device was signed out.",
    )

    _set_up(session, NEW_PASSWORD)
    check_entry(_last_password_entry(session), reads="Chose a new password")


def test_signing_in_and_out(session: Session) -> None:
    signed_in = _set_up(session)
    check_entry(the_entry(session, "auth.signed_in"), reads="Signed in")

    session.flush()
    service.sign_out(session, signed_in.token)
    service.sign_out(session, signed_in.token)
    check_entry(the_entry(session, "auth.signed_out"), reads="Signed out")


def test_signing_out_every_device(session: Session) -> None:
    _set_up(session)
    session.flush()
    service.sign_out_everywhere(session)

    check_entry(the_entry(session, "auth.signed_out"), reads="Signed out every device")


@pytest.mark.parametrize(
    ("other_devices", "under"),
    [
        (0, ""),
        (1, "Your other device was signed out."),
        (3, "Your 3 other devices were signed out."),
    ],
)
def test_changing_the_password_counts_the_other_devices(
    session: Session, other_devices: int, under: str
) -> None:
    _set_up(session)
    _add_expired_session(session)

    for _ in range(other_devices):
        service.sign_in(session, PASSWORD, ADDRESS)

    session.flush()
    service.change_password(session, PASSWORD, NEW_PASSWORD, ADDRESS)

    check_entry(_last_password_entry(session), reads="Changed the password", under=under)


def test_a_refused_password_failed_and_no_entry_holds_a_secret(
    session_factory: sessionmaker[Session],
) -> None:
    with unit_of_work(session_factory) as session:
        _set_up(session)
        service.sign_in(session, "wrong-password", ADDRESS)
        refused = the_entry(session, "auth.failed")

        check_entry(refused, reads="Refused 1 wrong password")
        assert refused.outcome is ActivityOutcome.FAILED

        written = " ".join(
            f"{entry.summary} {entry.changes} {entry.facts} {entry.items}"
            for entry in _entries(session)
        )

    for secret in (SETUP_CODE, PASSWORD, "wrong-password", ADDRESS):
        assert secret not in written
