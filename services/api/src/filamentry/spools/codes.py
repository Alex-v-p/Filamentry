"""Finding one spool by the short code on its label."""

import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.spools.books import load_book
from filamentry.spools.contracts import SpoolStock
from filamentry.spools.models import Spool
from filamentry.spools.stock import to_stock

_WHOLE_CODE = re.compile(r"([a-z]+)-?(\d{2,})", re.IGNORECASE | re.ASCII)


def find_by_code(session: Session, text: str) -> SpoolStock | None:
    """The spool with exactly this code, also when it is used up.

    "B-05" and "b05" are the same. Part of a code gives nothing.
    """
    code = _WHOLE_CODE.fullmatch(text.strip())

    if code is None:
        return None

    letters, digits = code.groups()
    spool_id = session.scalar(
        select(Spool.id).where(func.upper(Spool.code) == f"{letters}-{digits}".upper())
    )

    return None if spool_id is None else to_stock(load_book(session, spool_id))
