"""Whatever the order of weighings, prints, corrections and undos, the books keep agreeing."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from random import Random
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter, UndoAvailability
from filamentry.core.errors import DomainError
from filamentry.spools import service as spools
from filamentry.spools.administration import EntryKind, NewAdjustment, NewReading, WeighedWhen
from filamentry.spools.print_contracts import PrintReport, VoidReason
from tests.test_spools_shelf_support import (
    at,
    confirm,
    free,
    from_slot,
    load,
    over,
    running,
    spool,
    tell,
)
from tests.test_spools_support import used

pytestmark = pytest.mark.postgres


class _Life:
    """One spool in slot 1, and a random but valid life for it."""

    def __init__(self, session: Session, seed: int) -> None:
        self.session = session
        self.random = Random(seed)  # noqa: S311 - repeatable, not secret
        self.now = at("08:30")
        self.spool_id = spool(session, "Black A", 900)
        self.prints: list[PrintReport] = []
        self.settled: set[UUID] = set()
        load(session, self.spool_id, 1, at("08:05"))

    def step(self) -> None:
        self.now += timedelta(minutes=self.random.randint(1, 40))
        act = self.random.choice(
            [
                *(self.start, self.end, self.weigh, self.weigh, self.settle, self.settle),
                *(self.void, self.throw_away, self.wrong_number, self.tare, self.undo, self.undo),
            ]
        )

        try:
            with self.session.begin_nested():
                act()
        except DomainError:
            # Refused, so nothing may have changed; the checks after it look at that too.
            self.session.expire_all()

    def start(self) -> None:
        if all(one.has_ended for one in self.prints):
            estimate_g = self.random.choice([None, "20"])
            self.prints.append(running(from_slot(1, estimate_g), started_at=self.now))
            tell(self.session, self.prints[-1])

    def end(self) -> None:
        if self.prints and not self.prints[-1].has_ended:
            self.prints[-1] = over(self.prints[-1], self.now)
            tell(self.session, self.prints[-1])

    def weigh(self) -> None:
        open_print = next((one for one in self.prints if not one.has_ended), None)
        answer = None if open_print is None else self.random.choice([None, *WeighedWhen])
        left_g = free(self.session, self.spool_id).net_g or Decimal(0)
        gross_g = max(left_g, Decimal(0)) + 200 - self.random.randint(0, 5)
        spools.record_reading(
            self.session,
            OWNER,
            self.spool_id,
            NewReading(
                gross_g=max(gross_g, Decimal(230)),
                measured_at=self.now,
                when=answer,
                during_attempt_id=None
                if answer is None or open_print is None
                else open_print.attempt_id,
            ),
        )

    def settle(self) -> None:
        ended = [one for one in self.prints if one.has_ended]

        if not ended:
            return

        done = self.random.choice(ended)
        grams = self.random.choice([None, 0, 7, 12])
        line = used(self.spool_id, grams, 1)

        if grams:
            line = self.random.choice(
                [
                    line,
                    replace(line, part_after_unknown=True),
                    replace(line, after_weigh_in_g=Decimal(3)),
                ]
            )

        corrects = None

        if done.attempt_id in self.settled:
            corrects = spools.attempt_usage(self.session, done.attempt_id).settlement_number

        assert done.times.ended_by is not None
        confirm(self.session, done, line, corrects=corrects, ended=done.times.ended_by)
        self.settled.add(done.attempt_id)

    def void(self) -> None:
        if self.settled:
            attempt_id = self.random.choice(sorted(self.settled))
            reason = self.random.choice(list(VoidReason))
            key = f"void-{self.random.random()}"
            spools.void_usage(self.session, attempt_id, key, because=reason)
            self.settled.discard(attempt_id)

    def throw_away(self) -> None:
        self._adjust(EntryKind.DISPOSAL, 4)

    def wrong_number(self) -> None:
        self._adjust(EntryKind.CORRECTION, 500)

    def _adjust(self, kind: EntryKind, grams: int) -> None:
        change = NewAdjustment(kind, Decimal(grams), "", self.now)
        spools.adjust_spool(self.session, OWNER, self.spool_id, change)

    def tare(self) -> None:
        tare_g = Decimal(self.random.randint(195, 205))
        spools.correct_tare(self.session, OWNER, self.spool_id, tare_g)

    def undo(self) -> None:
        """Undoing and putting back leaves everything as it was; then it stays undone."""
        entries, _ = activity.list_events(
            self.session, ActivityFilter(item_ids=(self.spool_id,)), limit=50
        )
        possible = [
            entry
            for entry in entries
            if entry.undo.availability is UndoAvailability.POSSIBLE
            and entry.action.startswith(("spool.", "ledger."))
        ]

        if not possible:
            return

        entry = self.random.choice(possible)
        before = free(self.session, self.spool_id)
        undone = spools.undo(self.session, OWNER, entry.id)
        assert undone.event_id is not None
        put_back = spools.undo(self.session, OWNER, undone.event_id)

        assert free(self.session, self.spool_id) == before
        assert put_back.event_id is not None

        spools.undo(self.session, OWNER, put_back.event_id)


@pytest.mark.parametrize("seed", range(6))
def test_the_history_always_ends_at_what_is_on_the_spool(session: Session, seed: int) -> None:
    life = _Life(session, seed)

    for _ in range(30):
        life.step()
        now = free(session, life.spool_id)
        lines, _total = spools.spool_history(session, life.spool_id, limit=1, offset=0)
        explained = spools.explain_balance(session, life.spool_id)

        assert lines[0].left_g == now.net_g == explained.net_g
        assert now.new_plates_g is not None
        assert now.free_g is None or now.new_plates_g <= now.free_g

        if explained.counted and not now.is_upper_bound:
            assert explained.counted[-1].balance_g == now.net_g
