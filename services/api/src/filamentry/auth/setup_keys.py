"""What happened to a try to finish setup, for a page that got no answer and has no session yet.

Anybody on the network may ask, so this tells only about keys of setup, only how they ended, and
limits what a stranger can make it store.
"""

from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from filamentry.auth import service
from filamentry.auth.models import SetupKey
from filamentry.core.clock import utc_now
from filamentry.core.errors import Problem
from filamentry.core.idempotency import (
    SaveOutcome,
    SaveState,
    forget_unsaved,
    keep_refusal,
    known_outcome,
    look_up_save,
    try_to_hold_key,
    was_saved,
)

SETUP_SCOPE = "auth.set_up"

KEEP_FOR = timedelta(days=1)
MOST_KEYS = 1000


def _add_key(session: Session, key: str) -> None:
    """Remembers a key of setup that saved nothing. The oldest ones make room for it.

    Refusing the newest instead would let a stranger fill the table, and then the owner's page could
    not find out for a day what happened. A stranger can still push out keys that ended, by asking
    about ``MOST_KEYS`` others. That costs little:

    - A finished setup and one that still runs have no row here, so those stay known.
    - A forgotten refusal reads "closed": still true, but without its reason.
    - A forgotten key is open again. A first request with it that is still under way could then
      finish setup after all; it needs the right code, and the look-up then says "done".
    """
    stored = session.execute(select(func.count()).select_from(SetupKey)).scalar_one()
    too_many = stored + 1 - MOST_KEYS

    if too_many > 0:
        # Rows that another request is removing are skipped: two of them never wait for each other.
        oldest = session.scalars(
            select(SetupKey.key)
            .order_by(SetupKey.created_at, SetupKey.key)
            .limit(too_many)
            .with_for_update(skip_locked=True)
        ).all()
        session.execute(delete(SetupKey).where(SetupKey.key.in_(oldest)))
        forget_unsaved(session, oldest)

    session.add(SetupKey(key=key))


def keep_setup_refusal(session: Session, key: str, problem: Problem) -> Problem:
    """Keeps the reason with the key. Returns the problem to answer."""
    _add_key(session, key)

    return keep_refusal(session, key, problem)


def look_up_setup(session: Session, key: str) -> SaveOutcome:
    """Like ``look_up_save``: the page acts on it, so a key that saved nothing ends here."""
    if not try_to_hold_key(session, key):
        return SaveOutcome(state=SaveState.WORKING)

    if was_saved(session, scope=SETUP_SCOPE, key=key):
        return SaveOutcome(state=SaveState.DONE)

    outcome = known_outcome(session, key)

    if outcome is not None:
        is_about_setup = session.get(SetupKey, key) is not None

        return outcome if is_about_setup else SaveOutcome(state=SaveState.CLOSED)

    # Nothing to store: a setup that arrives after the password was chosen is refused anyway.
    if service.has_password(session):
        return SaveOutcome(state=SaveState.CLOSED)

    _add_key(session, key)

    return look_up_save(session, key)


def forget_old_keys(session: Session) -> None:
    forgotten = session.scalars(
        delete(SetupKey).where(SetupKey.created_at < utc_now() - KEEP_FOR).returning(SetupKey.key)
    ).all()

    forget_unsaved(session, forgotten)
