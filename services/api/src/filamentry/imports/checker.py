"""The sign of life of the part that checks files. It says nothing about the rest of the worker."""

from datetime import datetime

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.imports.models import CheckerSign

SIGN_INTERVAL_S = 15


def sign_loop(factory: sessionmaker[Session]) -> None:
    now = utc_now()

    with unit_of_work(factory) as session:
        session.execute(
            insert(CheckerSign)
            .values(id=1, seen_at=now)
            .on_conflict_do_update(index_elements=[CheckerSign.id], set_={"seen_at": now})
        )


def seen_at(session: Session) -> datetime | None:
    sign = session.get(CheckerSign, 1)

    return sign.seen_at if sign else None
