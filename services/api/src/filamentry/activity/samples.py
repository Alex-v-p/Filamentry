"""Entries that came with the demo data are written once, however often that is loaded (D9, C40)."""

import hashlib
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime

_seen: ContextVar[Counter[str] | None] = ContextVar("activity_samples_seen", default=None)


@contextmanager
def samples_once() -> Iterator[None]:
    """For loading the demo data: a sample entry in this block that is in the history already, from
    an earlier time, isn't added again. Entries are never deleted, so the earlier one is there."""
    token = _seen.set(Counter())

    try:
        yield
    finally:
        _seen.reset(token)


def key_of_sample(action: str, occurred_at: datetime | None, summary: str) -> str | None:
    """None outside such a block. The same words at the same moment twice in it are two entries."""
    seen = _seen.get()

    if seen is None or occurred_at is None:
        return None

    text = "\n".join((action, occurred_at.isoformat(), summary))
    seen[text] += 1

    return "sample:" + hashlib.sha256(f"{text}\n{seen[text]}".encode()).hexdigest()
