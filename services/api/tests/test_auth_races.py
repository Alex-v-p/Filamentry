"""Two transactions on the sign-in tables at the same moment."""

import threading
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.auth import service, sessions, throttle
from filamentry.auth.contracts import SignedIn
from filamentry.auth.models import SignInSession, Throttle
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.settings import get_settings

pytestmark = pytest.mark.postgres

Factory = sessionmaker[Session]

PASSWORD = "synthetic-password"
ADDRESS = "10.0.0.1"
OTHER_ADDRESS = "192.0.2.2"


@pytest.fixture
def signed_in(session_factory: Factory, monkeypatch: pytest.MonkeyPatch) -> SignedIn:
    monkeypatch.setenv("FILAMENTRY_AUTH_SETUP_TOKEN", "synthetic-setup-code")
    get_settings.cache_clear()

    with unit_of_work(session_factory) as session:
        attempt = service.set_up(session, "synthetic-setup-code", PASSWORD, ADDRESS)

    assert isinstance(attempt, SignedIn)

    return attempt


def _start_blocked(factory: Factory, work: Callable[[Session], Any]) -> tuple[Any, list[Any]]:
    """Runs ``work`` in its own transaction and checks that it has to wait."""
    results: list[Any] = []

    def run() -> None:
        with unit_of_work(factory) as session:
            results.append(work(session))

    thread = threading.Thread(target=run)
    thread.start()
    thread.join(timeout=0.5)

    assert thread.is_alive()

    return thread, results


def test_a_reset_waits_for_a_running_attempt(session_factory: Factory, signed_in: SignedIn) -> None:
    with unit_of_work(session_factory) as attempt:
        throttle.lock(attempt, ADDRESS)
        reset, results = _start_blocked(session_factory, service.reset_password)

        # Goes on to lock the credential: a deadlock if the reset already held it.
        service.sign_in(attempt, "wrong-password", ADDRESS)

    reset.join(timeout=10)

    assert results == [None]

    with session_factory() as session:
        assert not service.has_password(session)


def test_the_clean_up_waits_for_a_running_attempt(
    session_factory: Factory, signed_in: SignedIn
) -> None:
    """The attempt needs the row of its address, which the clean-up is about to delete."""
    with unit_of_work(session_factory) as session:
        service.sign_in(session, "wrong-password", ADDRESS)
        long_ago = utc_now() - throttle.FORGET_AFTER * 2
        session.execute(update(Throttle).values(last_failure_at=long_ago))

    with unit_of_work(session_factory) as attempt:
        throttle.lock(attempt, OTHER_ADDRESS)
        clean_up, results = _start_blocked(session_factory, service.end_quiet_series)

        # A new series starts, so only the old one is written down and nothing is deleted.
        service.sign_in(attempt, "wrong-password", ADDRESS)

    clean_up.join(timeout=10)

    assert results == [None]

    with session_factory() as session:
        failures = select(Throttle.failures).where(Throttle.address == ADDRESS)
        assert session.scalars(failures).one() == 1


def test_a_session_ended_during_its_renewal_is_not_signed_in(
    session_factory: Factory, signed_in: SignedIn
) -> None:
    with unit_of_work(session_factory) as session:
        session.execute(update(SignInSession).values(last_seen_at=utc_now() - timedelta(days=1)))

    with unit_of_work(session_factory) as other_device:
        sessions.end_all(other_device)
        request, results = _start_blocked(
            session_factory, lambda session: sessions.use(session, signed_in.token)
        )

    request.join(timeout=10)

    assert results == [None]
