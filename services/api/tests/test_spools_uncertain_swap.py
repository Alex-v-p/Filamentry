"""The slot question uses the owner's facts and needs neither a database nor a clock."""

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import Mock
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.core.signals import Provenance
from filamentry.printer import completion
from filamentry.printer.form_places import FormPlaces
from filamentry.printer.models import Attempt
from filamentry.spools import forms_shown, placement, print_answers, reopened_prints, slot_review
from filamentry.spools import service as spools
from filamentry.spools.contracts import AttemptToReview, ShownSpool, SlotKind, SlotStart, UsageLine
from filamentry.spools.forms_shown import SLOT_LINE_FACT, UNCERTAIN_LINE_FACT, uncertain_line_ids
from filamentry.spools.logged_uses import spools_of_logged
from filamentry.spools.models import (
    AttemptUsage,
    SettlementLine,
    SettlementRow,
    SlotInterval,
    Spool,
)
from filamentry.spools.open_lines import NOTHING_REOPENED, OpenLine, as_open_usage
from filamentry.spools.open_uses import open_uses
from filamentry.spools.print_contracts import KnownContent, MeasuredUse, PrintSpool, PrintUse
from filamentry.spools.print_facts import spool_for_line, start_of_line
from filamentry.spools.print_rows import PrintRows, stored_uses
from filamentry.spools.print_spools import PrintStretch, certain_spools
from filamentry.spools.reopened_prints import _SlotCandidates

BLACK_A = UUID(int=1)
BLACK_C = UUID(int=2)
PRINTER = UUID(int=3)


def hour(value: int) -> datetime:
    return datetime(2026, 1, 15, value, tzinfo=UTC)


def interval(
    spool_id: UUID | None,
    start: int,
    end: int | None,
    *,
    channel: int | None = 1,
    given: SlotStart = SlotStart.ENTERED,
) -> SlotInterval:
    return SlotInterval(
        printer_id=PRINTER,
        slot_kind=SlotKind.EXTERNAL if channel is None else SlotKind.FEEDER,
        channel=channel,
        spool_id=spool_id,
        loaded_from=hour(start),
        loaded_until=None if end is None else hour(end),
        start_given=given,
    )


@pytest.mark.parametrize(
    ("swap", "given", "other_slot_until", "ended", "candidates", "start_a"),
    [
        (9, SlotStart.ENTERED, None, 11, (BLACK_A,), 10),
        (11, SlotStart.UNKNOWN, None, 11, (BLACK_C, BLACK_A), 10),
        (12, SlotStart.UNKNOWN, None, 11, (BLACK_C, BLACK_A), 10),
        (12, SlotStart.UNKNOWN, None, None, (BLACK_C, BLACK_A), 10),
        (12, SlotStart.UNKNOWN, 11, 11, (BLACK_C,), None),
        (12, SlotStart.ENTERED, None, 11, (BLACK_C,), None),
        (9, SlotStart.UNKNOWN, None, 11, (BLACK_A,), 10),
    ],
)
@pytest.mark.parametrize("reverse", [False, True])
def test_plausible_use_is_bounded_by_owner_facts(
    swap: int,
    given: SlotStart,
    other_slot_until: int | None,
    ended: int | None,
    candidates: tuple[UUID, ...],
    start_a: int | None,
    *,
    reverse: bool,
) -> None:
    slots = [interval(BLACK_C, 8, swap), interval(BLACK_A, swap, None, given=given)]
    if other_slot_until:
        slots.append(interval(BLACK_A, 8, other_slot_until, channel=2))
    if reverse:
        slots.reverse()

    use = PrintUse(slot_kind=SlotKind.FEEDER, channel=1)
    stretch = PrintStretch(hour(10), hour(10), None if ended is None else hour(ended))
    stock = [Spool(id=spool_id) for spool_id in (BLACK_A, BLACK_C)]
    found = certain_spools(use, stretch, slots, stock, answered={BLACK_C})

    assert tuple(spool.spool_id for spool in found.spools) == candidates
    assert next((spool.began_at for spool in found.spools if spool.spool_id == BLACK_A), None) == (
        None if start_a is None else hour(start_a)
    )
    assert found.unanswered_swaps == ((BLACK_A,) if candidates == (BLACK_C, BLACK_A) else ())


def test_an_unknown_swap_overrides_an_estimate_until_a_time_places_it_outside_the_print() -> None:
    stock = [
        Spool(id=spool_id, material="PETG", colour_name="Black") for spool_id in (BLACK_A, BLACK_C)
    ]
    use = PrintUse(
        material="PETG",
        colour_name="Black",
        slot_kind=SlotKind.FEEDER,
        channel=1,
        estimate_g=Decimal("21.54"),
    )
    stretch = PrintStretch(hour(10), hour(10), hour(11))
    unknown = [interval(BLACK_C, 8, 12), interval(BLACK_A, 12, None, given=SlotStart.UNKNOWN)]
    definite = [interval(BLACK_C, 8, 12), interval(BLACK_A, 12, None)]

    split = certain_spools(use, stretch, unknown, stock)
    assert split.unanswered_swaps == (BLACK_C, BLACK_A)
    assert [spool.estimate_g for spool in split.spools] == [None, None]

    answered = certain_spools(use, stretch, unknown, stock, answered={BLACK_A, BLACK_C})
    assert answered.unanswered_swaps == ()
    assert [spool.spool_id for spool in answered.spools] == [BLACK_C, BLACK_A]

    [only] = certain_spools(use, stretch, definite, stock).spools
    assert (only.spool_id, only.estimate_g) == (BLACK_C, Decimal("21.54"))


@pytest.mark.parametrize("started", [None, 10], ids=["unknown print start", "known print start"])
def test_a_logged_print_considers_a_swap_saved_after_its_end(started: int | None) -> None:
    start = None if started is None else hour(started)
    end = hour(11)
    stretch = PrintStretch(start or end, start, end)
    a = interval(BLACK_A, 8, 12)
    told = KnownContent(SlotKind.FEEDER, 1, BLACK_A, hour(8))
    uses = (
        PrintUse(
            material="PETG",
            colour_name="Black",
            estimate_g=Decimal("21.54"),
            chosen_spool_id=BLACK_A,
            known_when_named=(told,),
        ),
    )
    stock = [
        Spool(id=spool_id, material="PETG", colour_name="Black") for spool_id in (BLACK_A, BLACK_C)
    ]

    unknown = interval(BLACK_C, 12, None, given=SlotStart.UNKNOWN)
    found = spools_of_logged(uses, stretch, (a, unknown), stock, answered=lambda _: {BLACK_A})
    assert [spool.spool_id for _, of_use in found for spool in of_use.spools] == [BLACK_A, BLACK_C]
    assert [spool_id for _, of_use in found for spool_id in of_use.unanswered_swaps] == [BLACK_C]
    assert [spool.estimate_g for _, of_use in found for spool in of_use.spools] == [None, None]

    known = interval(BLACK_C, 12, None)
    found = spools_of_logged(uses, stretch, (a, known), stock)
    [only] = [spool for _, of_use in found for spool in of_use.spools]
    assert (only.spool_id, only.estimate_g) == (BLACK_A, Decimal("21.54"))


def test_booking_again_uses_the_logged_spool_before_the_next_printer_report() -> None:
    attempt_id = UUID(int=4)
    told = KnownContent(SlotKind.FEEDER, 1, BLACK_A, hour(8))
    # The printer's first report after putting the print back still has no named spool.
    attempt = AttemptUsage(
        attempt_id=attempt_id,
        printer_id=PRINTER,
        is_voided=False,
        is_removed=False,
        settlement_number=2,
        simulated=False,
        started_at=hour(10),
        effective_at=hour(11),
        uses=stored_uses((PrintUse(known_when_named=(told,)),)),
    )
    restored = SettlementLine(
        id=UUID(int=5), attempt_id=attempt_id, spool_id=BLACK_A, grams=Decimal(9)
    )
    rows = PrintRows(
        attempts={attempt_id: attempt},
        lines={attempt_id: [restored]},
        entries={},
        ended_before=set(),
        settlements={},
        not_before={},
        slots={
            PRINTER: [
                interval(BLACK_A, 8, 12),
                interval(BLACK_C, 12, None, given=SlotStart.UNKNOWN),
            ],
        },
        stock=[Spool(id=spool_id, simulated=False) for spool_id in (BLACK_A, BLACK_C)],
    )

    found = rows.filaments_of(attempt)

    assert [spool.spool_id for _, of_use in found for spool in of_use.spools] == [BLACK_A, BLACK_C]
    assert [spool_id for _, of_use in found for spool_id in of_use.unanswered_swaps] == [BLACK_C]


@pytest.mark.parametrize("emptied", [SlotStart.ENTERED, SlotStart.UNKNOWN])
def test_the_same_unknown_move_dates_both_leaving_and_joining(emptied: SlotStart) -> None:
    use = PrintUse(slot_kind=SlotKind.FEEDER, channel=1)
    stretch = PrintStretch(hour(10), hour(10), hour(11))
    from_holder = interval(BLACK_C, 8, 12, channel=None)
    empty_holder = interval(None, 12, None, channel=None, given=emptied)
    slots = [
        interval(BLACK_A, 9, 12),
        interval(BLACK_C, 12, None, given=SlotStart.UNKNOWN),
        from_holder,
        empty_holder,
    ]
    stock = [Spool(id=spool_id) for spool_id in (BLACK_A, BLACK_C)]

    found = certain_spools(use, stretch, slots, stock, answered={BLACK_A})

    assert found.unanswered_swaps == ((BLACK_C,) if emptied is SlotStart.UNKNOWN else ())
    if emptied is SlotStart.UNKNOWN:
        [incoming] = [spool for spool in found.spools if spool.spool_id == BLACK_C]
        assert incoming.began_at == hour(10)


def test_an_unknown_move_keeps_an_earlier_definite_bound_on_the_source() -> None:
    third = UUID(int=3)
    stock = [Spool(id=spool_id) for spool_id in (BLACK_A, BLACK_C, third)]
    slots = [
        interval(BLACK_A, 9, 13),
        interval(third, 11, 12, channel=None),
        interval(BLACK_C, 12, 13, channel=None, given=SlotStart.UNKNOWN),
        interval(None, 13, None, channel=None, given=SlotStart.UNKNOWN),
        interval(BLACK_C, 13, None, given=SlotStart.UNKNOWN),
    ]
    use = PrintUse(slot_kind=SlotKind.FEEDER, channel=1)
    stretch = PrintStretch(hour(10), hour(10), hour(11))

    found = certain_spools(use, stretch, slots, stock)

    assert [spool.spool_id for spool in found.spools] == [BLACK_A]
    later = certain_spools(use, PrintStretch(hour(11), hour(11), hour(12)), slots, stock)
    assert [spool.spool_id for spool in later.spools] == [BLACK_A, BLACK_C]


def test_a_first_measurement_keeps_each_colour_and_the_origin_of_a_swap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempt = Attempt(id=UUID(int=4))
    offer = MeasuredUse(UUID(int=5), attempt.id, BLACK_A, Decimal(10), "basis", None, None)
    gap = PrintSpool(None, None, None, None, None)
    other = PrintSpool(BLACK_C, SlotKind.FEEDER, 1, None, None, from_uncertain_swap=True)
    places = (PrintSpool(BLACK_A, SlotKind.FEEDER, 1, None, None), other, gap, gap)
    monkeypatch.setattr(spools, "spools_of_print", Mock(return_value=places))

    measured, swap, first, second = completion._measured_lines(Mock(spec=Session), attempt, offer)
    assert measured.grams == 10 and measured.spool_id == BLACK_A
    assert swap.spool_id == BLACK_C and swap.from_slot_uncertainty
    assert first.spool_id is None and second.spool_id is None


def test_a_submitted_unknown_amount_and_an_omitted_slot_have_different_origins() -> None:
    form = FormPlaces(
        in_print=tuple(
            PrintSpool(spool, SlotKind.FEEDER, 1, None, None, from_uncertain_swap=True)
            for spool in (BLACK_A, BLACK_C)
        ),
    )
    owner_line = UsageLine(BLACK_A, 1, None, Provenance.MANUAL)

    named, omitted = form.with_open_lines((owner_line,))

    assert (named.spool_id, named.grams, named.from_slot_uncertainty) == (BLACK_A, None, False)
    assert (omitted.spool_id, omitted.grams, omitted.from_slot_uncertainty) == (BLACK_C, None, True)
    carried = FormPlaces(in_print=form.in_print, saved=(owner_line,))
    _, saved = carried.with_open_lines((UsageLine(BLACK_C, 1, Decimal(9), Provenance.MANUAL),))
    assert saved.spool_id == BLACK_A and not saved.from_slot_uncertainty

    carried = FormPlaces(in_print=form.in_print, saved=(owner_line, omitted))
    _, saved = carried.with_open_lines((owner_line,))
    assert saved.spool_id == BLACK_C and saved.from_slot_uncertainty


def test_a_historical_tag_on_an_owner_form_alone_does_not_prove_its_origin() -> None:
    row = SettlementRow(
        forms_shown=[[{"spool_id": str(BLACK_A), "is_answered": False, "channel": 1}]],
        opened_lines=[
            {UNCERTAIN_LINE_FACT: str(BLACK_A)},
            {UNCERTAIN_LINE_FACT: str(BLACK_C), "recorded_at_booking": True},
        ],
    )

    assert uncertain_line_ids([row]) == {BLACK_C}


@pytest.mark.parametrize(("earliest", "plausible"), [(9, [BLACK_A, BLACK_C]), (10, [BLACK_C])])
def test_first_seen_can_be_later_than_a_definite_swap(
    earliest: int,
    plausible: list[UUID],
) -> None:
    use = PrintUse(slot_kind=SlotKind.FEEDER, channel=1)
    stretch = PrintStretch(hour(11), None, hour(12), not_before=hour(earliest))
    slots = [interval(BLACK_A, 8, 10), interval(BLACK_C, 10, None)]
    stock = [Spool(id=spool_id) for spool_id in (BLACK_A, BLACK_C)]

    found = certain_spools(use, stretch, slots, stock)

    assert [spool.spool_id for spool in found.spools] == plausible


def test_a_replayed_provisional_opening_retains_its_origin() -> None:
    opened = OpenLine(UUID(int=4), BLACK_C, 1, from_uncertainty=True)

    restored = OpenLine.from_fact(opened.as_fact())

    assert as_open_usage(restored).from_slot_uncertainty


@pytest.mark.parametrize(
    ("corrected_at", "closed"), [(9, True), (12, False)], ids=["before print", "after print"]
)
def test_withdrawing_a_swap_time_preserves_which_open_line_came_from_the_slot(
    corrected_at: int, monkeypatch: pytest.MonkeyPatch, *, closed: bool
) -> None:
    attempt_id = UUID(int=4)
    owner_line = SettlementLine(
        id=UUID(int=5), attempt_id=attempt_id, spool_id=BLACK_A, channel=1, grams=None
    )
    slot_line = SettlementLine(
        id=UUID(int=6), attempt_id=attempt_id, spool_id=BLACK_C, channel=1, grams=None
    )
    slot_settlement = SettlementRow(
        forms_shown=[], opened_lines=[{SLOT_LINE_FACT: str(slot_line.id)}]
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
        uses=stored_uses((PrintUse(slot_kind=SlotKind.FEEDER, channel=1),)),
    )
    rows = PrintRows(
        attempts={attempt_id: attempt},
        lines={attempt_id: [owner_line, slot_line]},
        entries={},
        ended_before=set(),
        settlements={attempt_id: [slot_settlement]},
        not_before={},
        slots={
            PRINTER: [
                interval(BLACK_C, 8, 13),
                interval(BLACK_A, 13, None, given=SlotStart.UNKNOWN),
            ],
        },
        stock=[Spool(id=spool_id, simulated=False) for spool_id in (BLACK_A, BLACK_C)],
    )
    withdrawn = _SlotCandidates.of(rows)
    assert {line.spool_id for line in withdrawn.unanswered} == {BLACK_A, BLACK_C}
    assert withdrawn.became_uncertain == (slot_line,)
    assert withdrawn.ruled_out == frozenset()

    session = Mock(spec=Session)
    session.get_one.return_value = slot_settlement
    monkeypatch.setattr(reopened_prints, "book_lines", Mock(return_value=NOTHING_REOPENED))
    withdrawn.book(session)
    assert uncertain_line_ids([slot_settlement]) == {slot_line.id}

    corrected = _SlotCandidates.of(
        replace(
            rows,
            slots={
                PRINTER: [
                    interval(BLACK_C, 8, corrected_at),
                    interval(BLACK_A, corrected_at, None),
                ],
            },
        )
    )
    assert {line.spool_id for line in corrected.tracked} == {BLACK_C}
    assert {line.spool_id for line in corrected.ruled_out} == ({BLACK_C} if closed else set())


@pytest.mark.parametrize("channel", [1, None])
@pytest.mark.parametrize("uses", [(), (PrintUse(), PrintUse())])
def test_unreported_slot_uses_only_the_named_spools_history(
    channel: int | None, uses: tuple[PrintUse, ...]
) -> None:
    attempt_id = UUID(int=4)
    other = UUID(int=7)
    attempt = AttemptUsage(
        attempt_id=attempt_id,
        printer_id=PRINTER,
        is_voided=False,
        is_removed=False,
        settlement_number=1,
        simulated=False,
        started_at=hour(10),
        effective_at=hour(11),
        uses=stored_uses(uses),
    )
    line = SettlementLine(id=UUID(int=5), attempt_id=attempt_id, spool_id=BLACK_A, grams=Decimal(9))
    slots = [
        interval(BLACK_A, 8, 12, channel=channel),
        interval(BLACK_C, 12, None, channel=channel, given=SlotStart.UNKNOWN),
        interval(other, 13, None, channel=2, given=SlotStart.UNKNOWN),
    ]
    rows = PrintRows(
        attempts={attempt_id: attempt},
        lines={attempt_id: [line]},
        entries={},
        ended_before=set(),
        settlements={},
        not_before={},
        slots={PRINTER: slots},
        stock=[Spool(id=spool, simulated=False) for spool in (BLACK_A, BLACK_C, other)],
    )
    assert _SlotCandidates.of(rows).unanswered == {OpenLine(attempt_id, BLACK_C, channel)}
    line.channel = 2
    assert not _SlotCandidates.of(rows).unanswered


@pytest.mark.parametrize("edited_to", [9, 10, 12])
def test_definite_edits_do_not_retime_booked_use(edited_to: int) -> None:
    use = PrintUse(slot_kind=SlotKind.FEEDER, channel=1)
    stretch = PrintStretch(hour(8), hour(8), hour(13))
    stock = [Spool(id=spool_id) for spool_id in (BLACK_A, BLACK_C)]
    slots = [interval(BLACK_A, 7, edited_to), interval(BLACK_C, edited_to, None)]
    found = certain_spools(use, stretch, slots, stock)
    line = SettlementLine(spool_id=BLACK_C, channel=1, began_at=hour(11))
    assert start_of_line(line, spool_for_line(line, [(use, found)])) == hour(11)


@pytest.mark.parametrize("origin", ["line ID", "activity only", "repeat before upgrade check"])
@pytest.mark.parametrize("named", [False, True], ids=["omitted again", "owner named"])
def test_origin_before_and_after_a_repeat(
    monkeypatch: pytest.MonkeyPatch, origin: str, *, named: bool
) -> None:
    attempt_id = UUID(int=4)
    line = SettlementLine(id=UUID(int=5), attempt_id=attempt_id, spool_id=BLACK_C, channel=1)
    opening = OpenLine(attempt_id, BLACK_C, 1)
    active = SettlementRow(forms_shown=[], opened_lines=[])
    session = Mock(spec=Session)
    session.get_one.return_value = active
    session.scalars.return_value = [line]
    monkeypatch.setattr(forms_shown, "_row", Mock(return_value=active))
    monkeypatch.setattr(reopened_prints, "active_lines", Mock(return_value=[line]))
    monkeypatch.setattr(reopened_prints, "lines_opened_by", Mock(return_value=[opening]))
    if origin == "line ID":
        forms_shown.note_slot_line_origins(session, [(line, True)])

    def recover() -> None:
        candidates = _SlotCandidates(
            uncertain=frozenset({opening}),
            tracked=frozenset({opening})
            if line.id in uncertain_line_ids([active])
            else frozenset(),
        )
        monkeypatch.setattr(_SlotCandidates, "of", Mock(return_value=candidates))
        monkeypatch.setattr(reopened_prints, "load_prints", Mock())
        before = reopened_prints.UncertainSlotLines(session, [attempt_id])
        assert before.definite_openings(interval(BLACK_C, 12, None, given=SlotStart.UNKNOWN)) == []

    if origin != "repeat before upgrade check":
        recover()
        assert uncertain_line_ids([active]) == {line.id}
    place = ShownSpool(BLACK_C, SlotKind.FEEDER, 1, named_without_grams=named)
    forms_shown.note_form(session, attempt_id, 2, [place])
    forms_shown.note_form(session, attempt_id, 2, [place])
    recover()
    assert uncertain_line_ids([active]) == (set() if named else {line.id})


@pytest.mark.parametrize("given", [SlotStart.ENTERED, SlotStart.UNKNOWN])
@pytest.mark.parametrize("unknown_g", [None, 0, 5])
@pytest.mark.parametrize("uses", [(), (PrintUse(material="PETG"), PrintUse(material="PLA"))])
def test_unreported_filaments_keep_their_own_candidates(
    given: SlotStart, unknown_g: int | None, uses: tuple[PrintUse, ...]
) -> None:
    attempt_id, other = UUID(int=4), UUID(int=7)
    attempt = AttemptUsage(
        attempt_id=attempt_id,
        printer_id=PRINTER,
        settlement_number=1,
        is_voided=False,
        is_removed=False,
        simulated=False,
        started_at=hour(10),
        effective_at=hour(12),
        uses=stored_uses(uses),
    )
    lines = [
        SettlementLine(id=UUID(int=5), attempt_id=attempt_id, spool_id=BLACK_A, grams=Decimal(9)),
        SettlementLine(
            id=UUID(int=6),
            attempt_id=attempt_id,
            spool_id=None,
            grams=None if unknown_g is None else Decimal(unknown_g),
        ),
    ]
    since = 11 if given == SlotStart.ENTERED else 13
    rows = PrintRows(
        attempts={attempt_id: attempt},
        lines={attempt_id: lines},
        entries={},
        ended_before=set(),
        settlements={},
        not_before={},
        slots={
            PRINTER: [
                interval(BLACK_A, 8, since),
                interval(BLACK_C, since, None, given=given),
                interval(other, 8, None, channel=2),
            ]
        },
        stock=[
            Spool(id=spool, material="PETG" if spool == other else "PLA", simulated=False)
            for spool in (BLACK_A, BLACK_C, other)
        ],
    )
    held = open_uses(rows, attempt)
    assert {one.spool.spool_id for one in held if one.is_unknown_use} == {BLACK_C}
    assert {one.spool.spool_id for one in held} == (
        {BLACK_C} if unknown_g == 0 else {BLACK_C, other}
    )


@pytest.mark.parametrize("empty_at", [11, 12])
def test_withdrawn_time_after_empty_keeps_only_possible_prints(empty_at: int) -> None:
    slots = [
        interval(BLACK_A, 8, empty_at),
        interval(None, empty_at, 14),
        interval(BLACK_C, 14, None, given=SlotStart.UNKNOWN),
    ]
    use = PrintUse(slot_kind=SlotKind.FEEDER, channel=1)
    stretch = PrintStretch(hour(10), hour(10), hour(12))
    stock = [Spool(id=spool_id) for spool_id in (BLACK_A, BLACK_C)]
    found = certain_spools(use, stretch, slots, stock, answered={BLACK_A})
    assert found.unanswered_swaps == ((BLACK_C,) if empty_at == 11 else ())


def test_resolving_a_provisional_start_places_an_unsplit_booking_after_the_scale() -> None:
    attempt_id = UUID(int=4)
    line = SettlementLine(
        id=UUID(int=5),
        attempt_id=attempt_id,
        spool_id=BLACK_C,
        channel=1,
        began_at=hour(10),
        grams=Decimal(9),
        part_after_unknown=True,
    )
    settlement = SettlementRow(opened_lines=[{"provisional_start_line_id": str(line.id)}])
    use = PrintUse(slot_kind=SlotKind.FEEDER, channel=1)
    stretch = PrintStretch(hour(10), hour(10), hour(13))
    stock = [Spool(id=spool_id) for spool_id in (BLACK_A, BLACK_C)]
    for given, expected in [
        (SlotStart.UNKNOWN, 10),
        (SlotStart.ENTERED, 12),
        (SlotStart.UNKNOWN, 10),
    ]:
        slots = [interval(BLACK_A, 8, 12), interval(BLACK_C, 12, None, given=given)]
        found = certain_spools(use, stretch, slots, stock)
        spool = spool_for_line(line, [(use, found)], [settlement])
        assert start_of_line(line, spool) == hour(expected)


def test_surviving_review_uses_the_current_settlement_number() -> None:
    session = Mock(spec=Session)
    attempt_id, other = UUID(int=4), UUID(int=7)
    session.get_one.return_value = AttemptUsage(attempt_id=attempt_id, settlement_number=3)
    closed = AttemptToReview(attempt_id, 2, BLACK_A, None, hour(11), 1)
    kept = AttemptToReview(attempt_id, 2, other, Decimal(9), hour(11), 1)
    changed = slot_review.contradicted_by_content(
        session,
        [],
        [],
        hour(9),
        BLACK_C,
        [closed, kept],
        closed=[OpenLine(attempt_id, BLACK_A, 1)],
    )
    assert changed.to_ask == (replace(kept, settlement_number=3),)


def test_a_known_empty_slot_keeps_a_weighing_before_the_spool_joined() -> None:
    use = PrintUse(slot_kind=SlotKind.FEEDER, channel=1)
    stretch = PrintStretch(hour(10), hour(10), hour(13))
    slots = [interval(None, 8, 12), interval(BLACK_C, 12, None, given=SlotStart.UNKNOWN)]
    [spool] = certain_spools(use, stretch, slots, [Spool(id=BLACK_C)]).spools
    assert spool.began_at == hour(12)


def test_zero_grams_alone_do_not_identify_a_slot_the_printer_never_reported() -> None:
    attempt_id = UUID(int=4)
    attempt = AttemptUsage(
        attempt_id=attempt_id,
        printer_id=PRINTER,
        settlement_number=1,
        is_voided=False,
        is_removed=False,
        simulated=False,
        started_at=hour(10),
        effective_at=hour(12),
        uses=stored_uses(()),
    )
    line = SettlementLine(id=UUID(int=5), attempt_id=attempt_id, spool_id=BLACK_A, grams=Decimal(0))
    rows = PrintRows(
        attempts={attempt_id: attempt},
        lines={attempt_id: [line]},
        entries={},
        ended_before=set(),
        settlements={},
        not_before={},
        slots={PRINTER: [interval(BLACK_A, 8, 11), interval(BLACK_C, 11, None)]},
        stock=[Spool(id=spool, simulated=False) for spool in (BLACK_A, BLACK_C)],
    )
    assert open_uses(rows, attempt) == []


@pytest.mark.parametrize("before", ["spool", "unknown"])
def test_only_the_incoming_spool_has_a_provisional_start(
    monkeypatch: pytest.MonkeyPatch, before: str
) -> None:
    attempt_id = UUID(int=4)
    attempt = AttemptUsage(
        attempt_id=attempt_id,
        printer_id=PRINTER,
        settlement_number=1,
        is_voided=False,
        is_removed=False,
        simulated=False,
        started_at=hour(10),
        effective_at=hour(13),
        uses=stored_uses((PrintUse(slot_kind=SlotKind.FEEDER, channel=1),)),
    )
    rows = PrintRows(
        attempts={attempt_id: attempt},
        lines={},
        entries={},
        ended_before=set(),
        settlements={},
        not_before={},
        slots={
            PRINTER: [
                interval(BLACK_A, 8, 12),
                interval(BLACK_C, 12, None, given=SlotStart.UNKNOWN),
            ]
        },
        stock=[Spool(id=spool, simulated=False) for spool in (BLACK_A, BLACK_C)],
    )
    if before == "unknown":
        rows.slots[PRINTER].pop(0)
    session = Mock(spec=Session)
    session.execute.return_value.all.return_value = []
    monkeypatch.setattr(placement, "load_prints", Mock(return_value=rows))
    monkeypatch.setattr(placement, "counted_readings", Mock(return_value=[]))
    booked = placement.load_placement(session, attempt, [BLACK_A, BLACK_C])
    assert booked.provisional_starts == {BLACK_C}


@pytest.mark.parametrize("since", [0, 15])
def test_a_kept_unknown_and_the_reported_holder_ask_once(
    monkeypatch: pytest.MonkeyPatch, since: int
) -> None:
    """A merged log kept an unknown spool, even if the holder is now known from the start."""
    attempt_id = UUID(int=4)
    holder = PrintUse(slot_kind=SlotKind.EXTERNAL)
    # A spool already in the holder at the start is reported under the holder itself.
    named = (PrintUse(chosen_spool_id=BLACK_A),) if since else ()
    attempt = AttemptUsage(
        attempt_id=attempt_id,
        printer_id=PRINTER,
        is_removed=False,
        settlement_number=0,
        simulated=False,
        reported_started_at=hour(18).replace(minute=1),
        reported_ended_by=hour(18).replace(minute=40),
        uses=stored_uses((holder, *named, PrintUse())),
    )
    loaded = interval(BLACK_A, 18, None, channel=None)
    loaded.loaded_from = hour(18).replace(minute=since)
    rows = PrintRows(
        attempts={attempt_id: attempt},
        lines={},
        entries={},
        ended_before=set(),
        settlements={},
        not_before={},
        slots={PRINTER: [loaded]},
        stock=[Spool(id=spool, simulated=False) for spool in (BLACK_A, BLACK_C)],
    )
    monkeypatch.setattr(print_answers, "load_prints", Mock(return_value=rows))
    places = print_answers.spools_of_print(Mock(spec=Session), attempt_id)
    assert [place.slot_kind for place in places if place.spool_id is None] == [
        SlotKind.EXTERNAL if since else None
    ]
    assert BLACK_C in {use.spool.spool_id for use in open_uses(rows, attempt)}


def test_an_inferred_holder_gap_and_an_unanswered_plate_colour_are_separate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Black A was on the holder until 11. The hour before C and the white spool are unknown."""
    attempt_id = UUID(int=4)
    attempt = AttemptUsage(
        attempt_id=attempt_id,
        printer_id=PRINTER,
        settlement_number=0,
        simulated=False,
        reported_started_at=hour(10),
        reported_ended_by=hour(13),
        uses=stored_uses((PrintUse(colour_name="Black"), PrintUse(colour_name="White"))),
    )
    rows = PrintRows(
        attempts={attempt_id: attempt},
        lines={},
        entries={},
        ended_before=set(),
        settlements={},
        not_before={},
        slots={
            PRINTER: [
                interval(BLACK_A, 8, 11, channel=None),
                interval(BLACK_C, 12, None, channel=None),
            ]
        },
        stock=[Spool(id=spool, simulated=False) for spool in (BLACK_A, BLACK_C)],
    )
    monkeypatch.setattr(print_answers, "load_prints", Mock(return_value=rows))
    black = UsageLine(BLACK_A, None, Decimal(9), Provenance.MANUAL)
    places = print_answers.spools_of_print(Mock(spec=Session), attempt_id, answers=[black])
    gaps = [place.slot_kind for place in places if place.spool_id is None]
    assert gaps == [SlotKind.EXTERNAL, None]


@pytest.mark.parametrize(
    "swap", ["named during", "definite swap", "uncertain swap", "named then swapped"]
)
def test_correcting_one_colour_without_reported_slots_keeps_one_unknown(
    monkeypatch: pytest.MonkeyPatch, swap: str
) -> None:
    attempt_id, other = UUID(int=4), UUID(int=7)
    attempt = AttemptUsage(
        attempt_id=attempt_id,
        printer_id=PRINTER,
        is_voided=False,
        is_removed=False,
        settlement_number=1,
        simulated=False,
        started_at=hour(10),
        effective_at=hour(12),
        uses=stored_uses((PrintUse(colour_name="Black"), PrintUse(colour_name="White"))),
    )
    slots = {
        "named during": [interval(BLACK_A, 11, None)],
        "definite swap": [interval(BLACK_A, 8, 11), interval(BLACK_C, 11, None)],
        "uncertain swap": [
            interval(BLACK_A, 8, 13),
            interval(BLACK_C, 13, None, given=SlotStart.UNKNOWN),
        ],
        "named then swapped": [
            interval(BLACK_A, 11, 13),
            interval(BLACK_C, 13, None, given=SlotStart.UNKNOWN),
        ],
    }[swap]
    rows = PrintRows(
        attempts={attempt_id: attempt},
        lines={},
        entries={},
        ended_before=set(),
        settlements={},
        not_before={},
        slots={PRINTER: [*slots, interval(other, 8, None, channel=2)]},
        stock=[
            Spool(id=spool, colour_name="Black", simulated=False)
            for spool in (BLACK_A, BLACK_C, other)
        ],
    )
    session = Mock(spec=Session)
    monkeypatch.setattr(print_answers, "load_prints", Mock(return_value=rows))
    black = UsageLine(BLACK_A, None, Decimal(9), Provenance.MANUAL)
    first = FormPlaces(print_answers.spools_of_print(session, attempt_id, answers=[black]))
    saved = first.with_open_lines([black])
    assert [line.channel for line in saved if line.spool_id is None] == [None]
    rows.lines[attempt_id] = [
        SettlementLine(
            id=UUID(int=10 + index),
            attempt_id=attempt_id,
            spool_id=line.spool_id,
            channel=line.channel,
            grams=line.grams,
        )
        for index, line in enumerate(saved)
    ]
    form = FormPlaces(print_answers.spools_of_print(session, attempt_id), saved)
    corrected = replace(black, grams=Decimal(8))
    changed = form.with_open_lines([corrected])
    assert [line.channel for line in changed if line.spool_id is None] == [None]
    assert other in {one.spool.spool_id for one in open_uses(rows, attempt)}
    if swap != "named during":
        assert any(line.spool_id == BLACK_C and line.grams is None for line in changed)

    # Naming the second colour once must answer the remaining question.
    second = UsageLine(other, None, Decimal(5), Provenance.MANUAL)
    answered = form.with_open_lines([corrected, second])
    assert all(line.spool_id is not None for line in answered)
    if swap != "named during":
        assert any(line.spool_id == BLACK_C and line.grams is None for line in answered)
