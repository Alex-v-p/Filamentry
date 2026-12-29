"""A second question can only move its own unchanged line, once."""

from dataclasses import replace
from decimal import Decimal
from unittest.mock import Mock
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.spools import history, late_swaps
from filamentry.spools.contracts import SlotKind
from filamentry.spools.models import AttemptUsage, SettlementLine, SettlementRow, Spool
from filamentry.spools.print_contracts import KnownContent, PrintUse, UsageMove
from filamentry.spools.print_rows import PrintRows, stored_uses
from tests.test_spools_uncertain_swap import BLACK_A, BLACK_C, PRINTER, hour, interval


@pytest.mark.parametrize("channel", [1, None])
@pytest.mark.parametrize(
    ("change", "applies"),
    [
        ("other slot", True),
        ("same slot", False),
        ("owner correction", False),
        ("new line", False),
        ("already moved", False),
        ("undo", False),
        ("used up", False),
    ],
)
def test_a_late_answer_tracks_the_original_line(
    channel: int | None, change: str, *, applies: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempt_id = UUID(int=4)
    first, second = UUID(int=5), UUID(int=6)
    known = (
        KnownContent(SlotKind.FEEDER, 1, BLACK_A, hour(8)),
        KnownContent(SlotKind.FEEDER, 2, BLACK_C, hour(8)),
    )
    attempt = AttemptUsage(
        attempt_id=attempt_id,
        printer_id=PRINTER,
        is_voided=False,
        is_removed=False,
        settlement_number=2,
        simulated=False,
        started_at=hour(10),
        effective_at=hour(11),
        uses=stored_uses((PrintUse(chosen_spool_id=BLACK_A, known_when_named=known),)),
    )
    # The first answer moved 6 g from slot 2 to A. Those grams must never move again.
    moved = SettlementLine(settlement_id=second, spool_id=BLACK_A, channel=2, grams=Decimal(6))
    source = SettlementLine(
        settlement_id=second if change == "new line" else first,
        spool_id=BLACK_A,
        channel=channel,
        grams=Decimal(9),
    )
    rows = PrintRows(
        attempts={attempt_id: attempt},
        lines={attempt_id: [moved] if change == "already moved" else [source, moved]},
        entries={},
        ended_before=set(),
        settlements={
            attempt_id: [
                SettlementRow(id=first, number=1, forms_shown=[]),
                SettlementRow(id=second, number=2, forms_shown=[]),
            ]
        },
        not_before={},
        slots={PRINTER: [interval(BLACK_C, 9, None), interval(BLACK_A, 9, None, channel=2)]},
        stock=[],
    )
    session = Mock(spec=Session)
    session.get.return_value = Spool(retired_at=hour(12) if change == "used up" else None)
    monkeypatch.setattr(late_swaps, "lock_prints", Mock())
    monkeypatch.setattr(late_swaps, "lock_slots", Mock())
    monkeypatch.setattr(late_swaps, "load_prints", Mock(return_value=rows))
    facts = {"moved_channels": [1 if change == "same slot" else 2]}
    entry = Mock(facts={} if change == "owner correction" else facts)
    monkeypatch.setattr(
        history, "entry_of_settlement", Mock(return_value=None if change == "undo" else entry)
    )

    asked = UsageMove(attempt_id, 1, BLACK_A, BLACK_C, channel)
    now = replace(asked, settlement_number=2, named_in=1 if channel is None else None)
    assert late_swaps.moves_that_apply(session, [asked]) == ([now] if applies else [])
    assert not now.between.takes(moved.spool_id, moved.channel)
