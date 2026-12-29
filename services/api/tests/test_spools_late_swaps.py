"""A second question can only move its own unchanged line, once."""

from dataclasses import replace
from decimal import Decimal
from unittest.mock import Mock
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.core.signals import Provenance
from filamentry.spools import history, late_swaps, slot_review, voiding
from filamentry.spools.contracts import AttemptToReview, SlotChange, SlotKind
from filamentry.spools.models import AttemptUsage, SettlementLine, SettlementRow, Spool
from filamentry.spools.placement import Placement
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


@pytest.mark.parametrize("holder_first", [False, True])
@pytest.mark.parametrize("channel", [None, 2])
def test_the_holder_is_a_specific_place_even_without_a_number(
    monkeypatch: pytest.MonkeyPatch, channel: int | None, *, holder_first: bool
) -> None:
    attempt_id = UUID(int=4)
    known = (
        KnownContent(SlotKind.EXTERNAL, None, BLACK_A, hour(8)),
        KnownContent(SlotKind.FEEDER, 2, BLACK_C, hour(8)),
    )
    attempt = AttemptUsage(
        attempt_id=attempt_id,
        printer_id=PRINTER,
        settlement_number=1,
        is_voided=False,
        started_at=hour(10),
        effective_at=hour(11),
        uses=stored_uses(
            tuple(
                PrintUse(chosen_spool_id=spool, known_when_named=known)
                for spool in (BLACK_A, BLACK_C)
            )
        ),
    )
    lines = [
        SettlementLine(
            settlement_id=UUID(int=5),
            spool_id=spool,
            channel=slot,
            grams=Decimal(grams),
            provenance=Provenance.MANUAL,
        )
        for spool, slot, grams in [(BLACK_A, None, 9), (BLACK_C, channel, 6)]
    ]
    rows = PrintRows(
        attempts={attempt_id: attempt},
        lines={attempt_id: lines},
        entries={},
        ended_before=set(),
        settlements={attempt_id: [SettlementRow(id=UUID(int=5), number=1)]},
        not_before={},
        slots={
            PRINTER: [
                interval(BLACK_C, 9, None, channel=None),
                interval(BLACK_A, 9, None, channel=2),
            ]
        },
        stock=[],
    )
    session = Mock(spec=Session)
    session.get.return_value = Spool()
    monkeypatch.setattr(late_swaps, "lock_prints", Mock())
    monkeypatch.setattr(late_swaps, "lock_slots", Mock())
    monkeypatch.setattr(late_swaps, "load_prints", Mock(return_value=rows))
    monkeypatch.setattr(voiding, "active_lines", Mock(return_value=lines))
    monkeypatch.setattr(voiding, "measured_by_weighing", Mock(return_value={}))
    entry = Mock(facts={"moved_channels": ["external" if holder_first else 2]})
    monkeypatch.setattr(history, "entry_of_settlement", Mock(return_value=entry))
    holder = UsageMove(attempt_id, 1, BLACK_A, BLACK_C)
    feeder = UsageMove(attempt_id, 1, BLACK_C, BLACK_A, channel)
    placement = Mock(spec=Placement)
    first, second = (holder, feeder) if holder_first else (feeder, holder)
    [resolved] = late_swaps.moves_that_apply(session, [first])
    after = voiding._moved_lines(session, attempt, [resolved], placement)
    assert len(after) == 2
    attempt.settlement_number = 2
    rows.settlements[attempt_id].append(SettlementRow(id=UUID(int=6), number=2))
    lines[:] = [
        SettlementLine(
            settlement_id=next(
                (
                    line.settlement_id
                    for line in lines
                    if line.spool_id == one.spool_id
                    and line.channel == one.channel
                    and line.grams == one.grams
                ),
                UUID(int=6),
            ),
            spool_id=one.spool_id,
            channel=one.channel,
            grams=one.grams,
            provenance=one.provenance,
        )
        for one in after
    ]
    if holder_first:
        charged = [
            AttemptToReview(attempt_id, 2, BLACK_C, line.grams, hour(11), line.channel)
            for line in lines
        ]
        monkeypatch.setattr(slot_review, "_settled", Mock(return_value=charged))
        monkeypatch.setattr(slot_review, "load_prints", Mock(return_value=rows))
        session.scalars.return_value.all.return_value = []
        change = SlotChange(PRINTER, SlotKind.FEEDER, 2, BLACK_A, hour(9))
        pending = slot_review.charged_beside_no_content(session, change, hour(9))
        assert pending == (AttemptToReview(attempt_id, 2, BLACK_C, Decimal(6), hour(11), 2),)

    assert not late_swaps.moves_that_apply(session, [first])
    [resolved] = late_swaps.moves_that_apply(session, [second])
    final = voiding._moved_lines(session, attempt, [resolved], placement)
    assert {(one.spool_id, one.channel, one.grams) for one in final} == {
        (BLACK_A, 2, Decimal(6)),
        (BLACK_C, None, Decimal(9)),
    }
