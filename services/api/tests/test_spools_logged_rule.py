"""Which spools a print logged by hand holds, over every order of what happened and what was said.

The table is made from the parts below. What it expects comes from ``is_held_by``, which looks at
the print minute by minute: a spool is free only when it was surely in no slot that the print may
have used, or when the owner knew that and left it out, or when the print is confirmed and the slot
didn't change during it. While Black A was in no slot, only a spool that went in one during the
print counts (criterion 62). It uses nothing of the code it checks. Needs no database.

The print of Black A ends at 18:40, or still runs. It is logged at 18:45. Two white spools were in
slots 1 and 3 since 16:30. Then at most one thing happens to Black A, and one to a slot.
"""

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import product
from uuid import uuid4

import pytest

from filamentry.spools.contracts import SlotKind
from filamentry.spools.models import AttemptUsage, SettlementLine, SlotInterval, Spool
from filamentry.spools.open_uses import open_uses
from filamentry.spools.print_contracts import KnownContent, PrintUse
from filamentry.spools.print_rows import PrintRows, stored_uses

PRINTER, CLIP = uuid4(), uuid4()
IDS = {name: uuid4() for name in ("Black A", "Black C", "Black D", "White", "White 3")}


def clock(text: str) -> int:
    """In minutes."""
    hours, minutes = text.split(":")

    return int(hours) * 60 + int(minutes)


def moment(minute: int) -> datetime:
    return datetime(2026, 1, 5, tzinfo=UTC) + timedelta(minutes=minute)


FIRST, LOGGED, NOW = clock("16:00"), clock("18:45"), clock("19:00")


# --- What was in the slots ------------------------------------------------------------------------


@dataclass(frozen=True)
class Stay:
    slot: int
    spool: str
    since: int
    until: int | None = None
    came_back_from: int | None = None


type Slots = tuple[Stay, ...]

WHITE = (Stay(1, "White", clock("16:30")), Stay(3, "White 3", clock("16:30")))


def put(slots: Slots, slot: int, spool: str | None, since: int) -> Slots | None:
    """The owner says what is in a slot since then; ``spool`` None: "I don't know what's in it".
    None: the app refuses it, because something newer was said about the slot."""
    here = [stay for stay in slots if stay.slot == slot]

    if any(max(stay.since, stay.until or 0) > since for stay in here):
        return None

    kept = tuple(
        replace(stay, until=since) if stay.slot == slot and stay.until is None else stay
        for stay in slots
        if not (stay.slot == slot and stay.since == since)
    )

    return kept if spool is None else (*kept, Stay(slot, spool, since))


def content(slots: Slots, slot: int, minute: int) -> str | None:
    return next(
        (
            stay.spool
            for stay in slots
            if stay.slot == slot
            and stay.since <= minute
            and (stay.until is None or minute < stay.until)
        ),
        None,
    )


# --- One case -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Case:
    """``known``: the slots as they were when the owner logged the print, ``slots``: as they are
    now. ``start`` and ``end`` None: unknown, and still printing."""

    known: Slots
    slots: Slots
    start: int | None
    end: int | None
    is_confirmed: bool = False


def held(case: Case) -> set[str]:
    """What the code holds beside Black A."""
    stock = [
        Spool(id=spool_id, code=name, label=name, material="PETG", simulated=False)
        for name, spool_id in IDS.items()
    ]
    known = tuple(
        [
            KnownContent(SlotKind.FEEDER, stay.slot, IDS[stay.spool], *_times(stay))
            for stay in case.known
        ]
        + [
            KnownContent(SlotKind.FEEDER, stay.slot, None, moment(stay.until))
            for stay in case.known
            if stay.until is not None and content(case.known, stay.slot, stay.until) is None
        ]
    )
    use = PrintUse(chosen_spool_id=IDS["Black A"], known_when_named=known)
    started_at = None if case.start is None else moment(case.start)
    ended_at = None if case.end is None else moment(case.end)
    attempt = AttemptUsage(
        attempt_id=CLIP,
        printer_id=PRINTER,
        simulated=False,
        is_removed=False,
        is_voided=False,
        uses=stored_uses((use,)),
        settlement_number=1 if case.is_confirmed else 0,
        first_seen_at=ended_at or moment(LOGGED),
        reported_started_at=started_at,
        reported_ended_after=ended_at,
        reported_ended_by=ended_at,
        started_at=started_at,
        ended_after=ended_at,
        effective_at=ended_at,
    )
    line = SettlementLine(spool_id=IDS["Black A"], channel=None, grams=Decimal(9))
    rows = PrintRows(
        attempts={CLIP: attempt},
        lines={CLIP: [line]} if case.is_confirmed else {},
        entries={},
        ended_before=set(),
        not_before={},
        known_starts={},
        settlements={},
        slots={PRINTER: sorted(map(_row, case.slots), key=lambda row: row.loaded_from)},
        known_starts={},
        stock=stock,
    )
    names = {spool_id: name for name, spool_id in IDS.items()}

    return {names[one.spool.spool_id] for one in open_uses(rows, attempt)} - {"Black A"}


def _times(stay: Stay) -> tuple[datetime, datetime | None]:
    return moment(stay.since), None if stay.until is None else moment(stay.until)


def _row(stay: Stay) -> SlotInterval:
    since, until = _times(stay)

    return SlotInterval(
        printer_id=PRINTER,
        slot_kind=SlotKind.FEEDER,
        channel=stay.slot,
        spool_id=IDS[stay.spool],
        loaded_from=since,
        loaded_until=until,
        came_back_from=None if stay.came_back_from is None else moment(stay.came_back_from),
    )


# --- What it should be ----------------------------------------------------------------------------


def surely_printing(case: Case) -> range:
    last = (case.end or NOW) - 1

    return range(case.start if case.start is not None else min(LOGGED, last), last + 1)


def black_a_had_a_slot(case: Case) -> bool:
    """While it surely printed, by what is known now or by what was known at the logging."""
    return any(
        content(slots, slot, minute) == "Black A"
        for slots in (case.slots, case.known)
        for slot in (1, 3)
        for minute in surely_printing(case)
    )


def may_use(case: Case, slot: int, minute: int) -> bool:
    """Black A was in the printer while it surely printed: then from its slot, and from another one
    only before Black A went in. Black A was in no slot: then from any."""
    surely = surely_printing(case)
    stays = [
        stay
        for stay in case.slots
        if stay.spool == "Black A"
        and any(stay.since <= one and (stay.until is None or one < stay.until) for one in surely)
    ]

    if not stays or slot in {stay.slot for stay in stays}:
        return True

    return minute < min(stay.since for stay in stays)


def minutes_of(case: Case) -> range:
    """Every minute at which it printed, or may have."""
    return range(FIRST if case.start is None else case.start, case.end or NOW)


def is_held(case: Case, spool: str) -> bool:
    minutes = minutes_of(case)
    is_news = any(
        content(case.slots, slot, minute) == spool
        and may_use(case, slot, minute)
        and content(case.known, slot, minute) != spool
        for slot in (1, 3)
        for minute in minutes
    )
    # Its grams on Black A answer for the whole print, unless the slot changed during it.
    is_reopened = case.start is None or any(
        (content(case.slots, slot, minute) == spool)
        != (content(case.slots, slot, minute - 1) == spool)
        for slot in (1, 3)
        for minute in minutes[1:]
    )

    went_in = case.start is None or any(
        content(case.slots, slot, minute) == spool
        and content(case.slots, slot, minute - 1) != spool
        for slot in (1, 3)
        for minute in minutes[1:]
    )
    can_join = went_in or black_a_had_a_slot(case)

    return is_news and can_join and (is_reopened or not case.is_confirmed)


def is_unknown_spool_asked(case: Case) -> bool:
    """The slot became unknown at a minute of the print that wasn't entered when it was logged."""

    def became_unknown(slots: Slots, slot: int, minute: int) -> bool:
        return content(slots, slot, minute - 1) is not None and content(slots, slot, minute) is None

    minutes = minutes_of(case)

    return not case.is_confirmed and any(
        became_unknown(case.slots, slot, minute)
        and not became_unknown(case.known, slot, minute)
        and may_use(case, slot, minute)
        for slot in (1, 3)
        for minute in (minutes if case.start is None else minutes[1:])
    )


# --- The table ------------------------------------------------------------------------------------

# Where Black A is, and since when.
BLACK_A = [None, (1, "17:00"), (1, "18:10"), (3, "18:30")]
CHANGES = list(product((1, 3), ("Black C", None), ("17:30", "18:05", "18:20", "18:50")))
# The last one was logged with 18:01.
STARTS = ["18:01", None, "18:15"]
STATES = ["running", "ended", "confirmed"]


def cases() -> list[tuple[str, Case]]:
    found = []

    for black_a, change, is_known in product(BLACK_A, CHANGES, (True, False)):
        slot, spool, since = change
        steps: list[tuple[int, str | None, int]] = (
            [] if black_a is None else [(black_a[0], "Black A", clock(black_a[1]))]
        )
        later = (slot, spool, clock(since))
        known = _said(sorted([*steps, later], key=lambda step: step[2]) if is_known else steps)
        now = known if is_known or known is None else put(known, *later)

        if known is None or now is None:
            continue

        for start, state in product(STARTS, STATES):
            case = Case(
                known,
                now,
                None if start is None else clock(start),
                None if state == "running" else clock("18:40"),
                state == "confirmed",
            )
            entered = "before" if is_known else "after"
            name = (
                f"{state} from {start}, Black A {black_a}, {spool} in {slot} since {since}"
                f" entered {entered} logging"
            )
            found.append((name, case))

    return found


def _said(steps: list[tuple[int, str | None, int]]) -> Slots | None:
    slots: Slots | None = WHITE

    for slot, spool, since in steps:
        slots = None if slots is None else put(slots, slot, spool, since)

    return slots


CASES = cases()


@pytest.mark.parametrize("case", [case for _, case in CASES], ids=[name for name, _ in CASES])
def test_a_spool_is_only_free_when_it_surely_was_not_used_or_was_left_out(case: Case) -> None:
    found = held(case)

    # Black D is on the shelf, so only the line "Unknown spool" can hold it.
    assert ("Black D" in found) == is_unknown_spool_asked(case)

    if "Black D" not in found:
        assert ("Black C" in found) == is_held(case, "Black C")
        assert ("White" in found) == is_held(case, "White")


def test_the_table_has_both_answers_for_every_state() -> None:
    for is_confirmed in (True, False):
        answers = {
            is_held(case, "Black C") for _, case in CASES if case.is_confirmed == is_confirmed
        }
        assert answers == {True, False}

    assert any(is_unknown_spool_asked(case) for _, case in CASES)


# --- The cases that D4 writes out, and those about one spool twice --------------------------------


def stay(
    slot: int, spool: str, since: str, until: str | None = None, *, back: str | None = None
) -> Stay:
    """``back``: from when an undo gave it back."""
    ended = None if until is None else clock(until)

    return Stay(slot, spool, clock(since), ended, None if back is None else clock(back))


START, END = clock("18:01"), clock("18:40")
ONLY_A = (stay(1, "Black A", "17:00"),)
C_THEN_WHITE = (stay(1, "Black C", "17:00", "17:30"), stay(1, "White", "17:30"))
C_THEN_A = (stay(1, "Black C", "17:00", "18:10"), stay(1, "Black A", "18:10"))


@pytest.mark.parametrize(
    ("known", "slots", "end", "is_confirmed", "expected"),
    [
        # Criterion 59: Unknown since 18:10, not entered yet.
        (ONLY_A, (stay(1, "Black A", "17:00", "18:10"),), None, False, {"Black C", "Black D"}),
        (ONLY_A, (stay(1, "Black A", "17:00", "18:10"),), END, True, set()),
        # Unknown from 18:20 to 18:30, known when it was logged.
        (
            (stay(1, "Black A", "17:00", "18:20"), stay(1, "Black A", "18:30")),
            (stay(1, "Black A", "17:00", "18:20"), stay(1, "Black A", "18:30")),
            None,
            False,
            set(),
        ),
        # "Unknown since" becomes 18:10.
        (
            (stay(1, "Black A", "17:00", "18:20"), stay(1, "Black A", "18:30")),
            (stay(1, "Black A", "17:00", "18:10"), stay(1, "Black A", "18:30")),
            None,
            False,
            {"Black C", "Black D"},
        ),
        (
            (stay(1, "Black A", "17:00", "18:20"), stay(1, "Black A", "18:30")),
            (stay(1, "Black A", "17:00", "18:10"), stay(1, "Black A", "18:30")),
            END,
            True,
            set(),
        ),
        # Unknown since 18:05 and Black A since 18:10, which is undone.
        (
            (stay(1, "White", "16:30", "18:05"), stay(1, "Black A", "18:10")),
            (stay(1, "White", "16:30", "18:05"),),
            None,
            False,
            set(),
        ),
        # Criterion 60: the change to Black A is undone, and that is undone too.
        (C_THEN_A, (stay(1, "Black C", "17:00", back="18:10"),), END, True, {"Black C"}),
        (C_THEN_A, C_THEN_A, END, True, set()),
        # Black A was in slot 3.
        (
            C_THEN_A,
            (stay(1, "Black C", "17:00", back="18:10"), stay(3, "Black A", "17:00")),
            END,
            True,
            set(),
        ),
        # "Since when" of Black A becomes 18:20.
        (
            C_THEN_A,
            (stay(1, "Black C", "17:00", "18:20"), stay(1, "Black A", "18:20")),
            END,
            True,
            {"Black C"},
        ),
        # And 19:00, after the print: the question of H33.7.
        (
            C_THEN_A,
            (stay(1, "Black C", "17:00", "19:00"), stay(1, "Black A", "19:00")),
            END,
            True,
            set(),
        ),
        # After that undo another spool goes in when the print is over.
        (
            C_THEN_A,
            (stay(1, "Black C", "17:00", "19:30", back="18:10"), stay(1, "White", "19:30")),
            END,
            True,
            {"Black C"},
        ),
        # "Leave it", and then something from after the print is undone.
        (
            ONLY_A,
            (stay(1, "Black A", "17:00", "17:30"), stay(1, "Black C", "17:30", back="19:30")),
            END,
            True,
            set(),
        ),
        # Criterion 62: Black A was in no slot, now or when the print was logged.
        ((), (stay(1, "Black C", "17:00"),), END, True, set()),
        ((), (stay(1, "Black C", "17:00"),), None, False, set()),
        ((), (stay(1, "Black C", "18:10"),), END, True, {"Black C"}),
        (C_THEN_WHITE, (stay(1, "Black C", "17:00", back="17:30"),), END, True, set()),
        (C_THEN_WHITE, (stay(1, "Black C", "17:00", back="17:30"),), None, False, set()),
        (
            (stay(1, "Black C", "17:00", "18:10"), stay(1, "White", "18:10")),
            (stay(1, "Black C", "17:00", back="18:10"),),
            END,
            True,
            set(),
        ),
        (
            (stay(1, "Black C", "18:10", "18:20"), stay(1, "White", "18:20")),
            (stay(1, "Black C", "18:10", back="18:20"),),
            END,
            True,
            {"Black C"},
        ),
        # Black C turns out to have been there for less time than was known.
        (
            (stay(1, "Black A", "17:00", "18:10"), stay(1, "Black C", "18:10")),
            (stay(1, "Black A", "17:00", "18:20"), stay(1, "Black C", "18:20")),
            END,
            True,
            set(),
        ),
        # It left, and was put in again after the logging.
        (
            C_THEN_A,
            (
                stay(1, "Black C", "17:00", "18:10"),
                stay(1, "Black A", "18:10", "18:20"),
                stay(1, "Black C", "18:20"),
            ),
            END,
            True,
            {"Black C"},
        ),
        (
            (stay(1, "Black C", "17:00"),),
            (stay(1, "Black C", "17:00", "18:10"), stay(1, "Black C", "18:20")),
            END,
            True,
            {"Black C"},
        ),
    ],
)
def test_what_design_writes_out(
    known: Slots, slots: Slots, end: int | None, expected: set[str], *, is_confirmed: bool
) -> None:
    assert held(Case(known, slots, START, end, is_confirmed)) - {"White", "White 3"} == expected


@pytest.mark.parametrize("is_confirmed", [True, False])
def test_c62_without_a_start_a_spool_from_long_before_can_have_gone_in_during_it(
    *, is_confirmed: bool
) -> None:
    now = (stay(1, "Black C", "17:00"),)

    assert held(Case((), now, None, END, is_confirmed)) == {"Black C"}


@pytest.mark.parametrize("is_confirmed", [True, False])
def test_a_start_that_was_unknown_when_a_known_swap_was_left_out(*, is_confirmed: bool) -> None:
    """Black C was in slot 1 from 18:05 to 18:15, and then Black A. Logged at 18:30 without a start,
    which is 18:01 on the form."""
    slots = (stay(1, "Black C", "18:05", "18:15"), stay(1, "Black A", "18:15"))

    assert held(Case(slots, slots, START, END, is_confirmed)) == set()
