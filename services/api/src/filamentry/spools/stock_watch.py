"""Seeing what a slot change does to the spools of the prints that were going on."""

from types import TracebackType
from typing import Self
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.spools.books import load_books
from filamentry.spools.free_filament_types import FreeFilament
from filamentry.spools.models import Spool
from filamentry.spools.open_uses import open_gaps, open_uses
from filamentry.spools.print_rows import load_prints, open_or_unclear
from filamentry.spools.stock import mark_stock_changed


class StockWatch:
    """Marks every spool for which something changed inside the ``with`` block.

    What is in a slot decides which spools a print holds, and that can be any spool. Requires the
    lock on all spools in use (``lock_spools_in_use``).
    """

    def __init__(self, session: Session) -> None:
        self._session = session
        self._before: dict[UUID, FreeFilament] = {}
        self._waiting_before: set[tuple[UUID, UUID | int | None]] = set()
        # Confirmed prints that got a spool without a line.
        self.opened: tuple[UUID, ...] = ()

    def __enter__(self) -> Self:
        self._before = self._free()
        self._waiting_before = self._without_line()

        return self

    def __exit__(
        self,
        error_type: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if error is not None:
            return

        self._session.flush()
        after = self._free()
        mark_stock_changed(
            self._session,
            {spool_id for spool_id, free in after.items() if self._before.get(spool_id) != free},
        )
        opened = self._without_line() - self._waiting_before
        self.opened = tuple(sorted({attempt_id for attempt_id, _ in opened}))

    def _free(self) -> dict[UUID, FreeFilament]:
        in_use = self._session.scalars(select(Spool.id).where(Spool.retired_at.is_(None))).all()

        return {spool_id: book.free for spool_id, book in load_books(self._session, in_use).items()}

    def _without_line(self) -> set[tuple[UUID, UUID | int | None]]:
        """Confirmed prints with a spool that joined them and for which nothing is confirmed, or
        with a slot, by its number, that became unknown."""
        rows = load_prints(self._session, [open_or_unclear()])
        found: set[tuple[UUID, UUID | int | None]] = set()

        for attempt_id, attempt in rows.attempts.items():
            found |= {
                (attempt_id, use.spool.spool_id)
                for use in open_uses(rows, attempt)
                if use.is_unknown_use
            }
            found |= {(attempt_id, use.channel) for use, _ in open_gaps(rows, attempt)}

        return found
