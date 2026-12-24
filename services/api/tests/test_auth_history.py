"""What the history says about signing in, in the words of D9 and without any secret."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    APP,
    OWNER,
    ActivityEntry,
    ActivityFilter,
    ActivityOutcome,
)
from filamentry.auth import jobs, service
from filamentry.auth.contracts import SignedIn
from filamentry.auth.models import SignInSession, Throttle
from filamentry.core.clock import utc_now
from filamentry.core.correlation import correlation
from filamentry.core.database import unit_of_work
from filamentry.core.settings import get_settings
from filamentry.library import service as library
from filamentry.library.contracts import NewModel
from tests.test_activity_sentences_support import check_entry, the_entry

pytestmark = pytest.mark.postgres

SETUP_CODE = "synthetic-setup-code"
PASSWORD = "synthetic-password"
NEW_PASSWORD = "another-synthetic-password"
WRONG_PASSWORD = "wrong-password"
ADDRESS = "192.0.2.7"

Factory = sessionmaker[Session]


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
    check_entry(
        _last_password_entry(session), reads="Set up Filamentry", under="With an empty library."
    )

    service.reset_password(session)
    check_entry(
        the_entry(session, "auth.password_reset"),
        reads="Reset the password",
        under="By the command on the server. Every device was signed out.",
    )

    _set_up(session, NEW_PASSWORD)
    check_entry(_last_password_entry(session), reads="Chose a new password")


@pytest.mark.parametrize("is_archived", [False, True])
def test_a_first_password_for_a_library_with_models_says_nothing_about_it(
    session: Session, is_archived: bool
) -> None:
    """The app was used with sign-in turned off before."""
    model_id = library.create_model(session, OWNER, NewModel(name="Cable comb")).model_id
    session.flush()

    if is_archived:
        library.set_archived(session, OWNER, model_id, True)

    _set_up(session)

    check_entry(_last_password_entry(session), reads="Set up Filamentry", under="")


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
    own_token = _set_up(session).token
    _add_expired_session(session)

    for _ in range(other_devices):
        service.sign_in(session, PASSWORD, ADDRESS)

    session.flush()
    service.change_password(session, PASSWORD, NEW_PASSWORD, ADDRESS, replaces_token=own_token)

    check_entry(_last_password_entry(session), reads="Changed the password", under=under)


def test_a_session_that_ended_meanwhile_does_not_hide_another_device(session: Session) -> None:
    own_token = _set_up(session).token

    for _ in range(2):
        service.sign_in(session, PASSWORD, ADDRESS)

    session.flush()
    # Another tab of this browser, after the change was let through and before it ran.
    service.sign_out(session, own_token)

    changed = service.change_password(
        session, PASSWORD, NEW_PASSWORD, ADDRESS, replaces_token=own_token
    )

    assert isinstance(changed, SignedIn)
    assert changed.sessions_ended == 2


# --- Wrong passwords ----------------------------------------------------------------------------


def _try_wrong_passwords(session: Session, count: int, address: str = ADDRESS) -> datetime:
    """Without the waiting in between. Returns the time of the last try."""
    for _ in range(count):
        service.sign_in(session, WRONG_PASSWORD, address)
        session.execute(update(Throttle).values(blocked_until=utc_now()))

    return session.scalars(
        select(Throttle.last_failure_at).where(Throttle.address == address)
    ).one()


def _let_time_pass(session: Session, passed: timedelta) -> None:
    for entry in session.scalars(select(Throttle)):
        entry.last_failure_at -= passed

    session.flush()


def _refusals(session: Session) -> list[ActivityEntry]:
    return [entry for entry in _entries(session) if entry.action == "auth.failed"]


def test_the_right_password_ends_a_series_of_wrong_ones(session: Session) -> None:
    _set_up(session)
    last_try = _try_wrong_passwords(session, 3)
    assert _refusals(session) == []

    service.sign_in(session, PASSWORD, ADDRESS)
    refused = the_entry(session, "auth.failed")

    check_entry(refused, reads="Refused 3 wrong passwords")
    assert refused.outcome is ActivityOutcome.FAILED
    assert (refused.actor_type, refused.actor_name) == (APP.type, APP.name)
    assert refused.occurred_at == last_try


def test_a_series_that_stopped_is_written_down_once(session_factory: Factory) -> None:
    with unit_of_work(session_factory) as session:
        _set_up(session)
        _try_wrong_passwords(session, 1)

    jobs.remove_expired(session_factory)

    with unit_of_work(session_factory) as session:
        assert _refusals(session) == []
        _let_time_pass(session, timedelta(minutes=16))

    jobs.remove_expired(session_factory)
    jobs.remove_expired(session_factory)

    with session_factory() as session:
        check_entry(the_entry(session, "auth.failed"), reads="Refused 1 wrong password")


def test_a_try_after_a_quiet_time_starts_a_new_series(session: Session) -> None:
    """Also when the clean-up did not come by in between."""
    _set_up(session)
    _try_wrong_passwords(session, 2)
    _let_time_pass(session, timedelta(minutes=16))
    _try_wrong_passwords(session, 1)

    check_entry(the_entry(session, "auth.failed"), reads="Refused 2 wrong passwords")

    service.sign_in(session, PASSWORD, ADDRESS)

    assert [entry.summary for entry in _refusals(session)] == [
        "Refused 2 wrong passwords",
        "Refused 1 wrong password",
    ]


def test_a_reset_ends_the_series_of_every_address(session: Session) -> None:
    _set_up(session)
    _try_wrong_passwords(session, 2)
    _try_wrong_passwords(session, 1, "192.0.2.8")

    service.reset_password(session)

    assert [entry.summary for entry in _refusals(session)] == [
        "Refused 2 wrong passwords",
        "Refused 1 wrong password",
    ]


def test_codes_and_the_present_password_count_in_the_same_series(session: Session) -> None:
    service.set_up(session, "wrong-code", PASSWORD, ADDRESS)
    _set_up(session)
    check_entry(the_entry(session, "auth.failed"), reads="Refused 1 wrong password")

    service.sign_in(session, WRONG_PASSWORD, ADDRESS)
    service.change_password(session, WRONG_PASSWORD, NEW_PASSWORD, ADDRESS)
    service.change_password(session, PASSWORD, NEW_PASSWORD, ADDRESS)

    assert _refusals(session)[-1].summary == "Refused 2 wrong passwords"


def test_a_series_is_no_step_of_the_sign_in_that_ended_it(session: Session) -> None:
    with correlation():
        _set_up(session)
        _try_wrong_passwords(session, 1)
        service.sign_in(session, PASSWORD, ADDRESS)

    entries = _entries(session)
    of_the_series = {entry.correlation_id for entry in _refusals(session)}
    of_the_owner = {entry.correlation_id for entry in entries if entry.action != "auth.failed"}

    assert not of_the_series & of_the_owner


def test_no_entry_holds_a_secret_or_an_address(session: Session) -> None:
    _set_up(session)
    _try_wrong_passwords(session, 2)
    service.change_password(session, PASSWORD, NEW_PASSWORD, ADDRESS)
    service.reset_password(session)
    session.flush()

    written = " ".join(
        session.scalars(text("SELECT row_to_json(entry)::text FROM activity_events entry"))
    )

    for secret in (SETUP_CODE, PASSWORD, NEW_PASSWORD, WRONG_PASSWORD, ADDRESS):
        assert secret not in written
