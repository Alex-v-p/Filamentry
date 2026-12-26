"""A spool that is named in a slot while a print runs, after it was weighed (D4, "Spool changed in
the middle of a print" and criterion 53).

Clip prints from slot 1 from 18:01. A spool that held 192 g is weighed at 172 g at 18:12 and named
in slot 1 at 18:15. The print took 30 g.
"""

from datetime import datetime
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.core.errors import ConflictError
from filamentry.printer.form_places import FormPlaces
from filamentry.spools import service as spools
from filamentry.spools.administration import WeighedWhen
from filamentry.spools.attempts import active_lines
from filamentry.spools.contracts import SettlementResult, SlotChange, SlotKind, UsageLine
from filamentry.spools.models import SlotInterval
from filamentry.spools.print_contracts import PrintReport, PrintUse
from filamentry.spools.settlements import as_usage
from tests.test_spools_shelf_support import (
    PRINTER,
    WEIGHED_DURING,
    at,
    free,
    from_slot,
    load,
    name_now,
    over,
    running,
    spool,
    tell,
    weigh_scale,
)
from tests.test_spools_shelf_support import confirm as settle_print
from tests.test_spools_support import used

pytestmark = pytest.mark.postgres

NAMED = at("18:15")


@pytest.fixture
def black_a(session: Session) -> UUID:
    return spool(session, "Black A", 192)


@pytest.fixture
def black_b(session: Session) -> UUID:
    """Fits the print too, and lies on the shelf."""
    return spool(session, "Black B", 158)


def start_clip(session: Session) -> PrintReport:
    report = running(from_slot(1), label="Clip")
    tell(session, report)

    return report


def finish(session: Session, report: PrintReport) -> PrintReport:
    done = over(report)
    tell(session, done)

    return done


def set_unknown(session: Session, since: datetime) -> None:
    spools.clear_slot(session, OWNER, SlotChange(PRINTER, SlotKind.FEEDER, 1, None, since))


def confirm(
    session: Session, report: PrintReport, *lines: UsageLine, corrects: int | None = None
) -> SettlementResult:
    """As the form of the print does it: the ledger gets what the owner left open too."""
    places = FormPlaces(
        spools.spools_of_print(session, report.attempt_id),
        tuple(as_usage(line) for line in active_lines(session, report.attempt_id)),
    )

    return settle_print(session, report, *places.with_open_lines(lines), corrects=corrects)


def amount(session: Session, spool_id: UUID) -> tuple[object, bool]:
    """What is left, and whether that is "at most"."""
    now = free(session, spool_id)

    return now.net_g, now.is_upper_bound


def assert_asks_what_came_after(session: Session, done: PrintReport, *lines: UsageLine) -> None:
    with pytest.raises(ConflictError) as asked, session.begin_nested():
        confirm(session, done, *lines)

    assert asked.value.code == "weigh_in_during_print"


# --- Criterion 53 ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("after_g", "left_g"), [(10, 162), (0, 172)])
def test_after_it_started_takes_off_only_what_came_after_the_weighing(
    session: Session, black_a: UUID, after_g: int, left_g: int
) -> None:
    clip = start_clip(session)
    weigh_scale(session, black_a, 372, WEIGHED_DURING, WeighedWhen.AFTER_START, clip.attempt_id)
    name_now(session, black_a, 1, NAMED)
    assert amount(session, black_a) == (172, True)

    done = finish(session, clip)
    unknown_spool = used(None, 0)
    assert_asks_what_came_after(session, done, used(black_a, 30), unknown_spool)

    confirm(session, done, used(black_a, 30, after_weigh_in_g=after_g), unknown_spool)
    assert amount(session, black_a) == (left_g, False)


def test_in_a_slot_known_to_be_empty_it_was_weighed_before_the_print(
    session: Session, black_a: UUID
) -> None:
    load(session, None, 1, at("08:05"))
    clip = start_clip(session)
    weigh_scale(session, black_a, 372, WEIGHED_DURING)
    name_now(session, black_a, 1, NAMED)
    assert amount(session, black_a) == (172, False)

    confirm(session, finish(session, clip), used(black_a, 30))
    assert amount(session, black_a) == (142, False)


def test_before_the_print_started_stays_before_in_an_unknown_slot(
    session: Session, black_a: UUID
) -> None:
    clip = start_clip(session)
    weigh_scale(session, black_a, 372, WEIGHED_DURING, WeighedWhen.BEFORE, clip.attempt_id)
    name_now(session, black_a, 1, NAMED)
    assert amount(session, black_a) == (172, False)

    confirm(session, finish(session, clip), used(black_a, 30), used(None, 0))
    assert amount(session, black_a) == (142, False)


def test_with_an_earlier_time_a_weighing_before_it_was_before_the_print(
    session: Session, black_a: UUID
) -> None:
    clip = start_clip(session)
    weigh_scale(session, black_a, 372, WEIGHED_DURING)
    load(session, black_a, 1, at("18:13"))
    assert amount(session, black_a) == (172, False)

    confirm(session, finish(session, clip), used(black_a, 30), used(None, 0))
    assert amount(session, black_a) == (142, False)


# --- Nothing was asked at the weighing ------------------------------------------------------------


@pytest.mark.parametrize("since_unknown", [False, True], ids=["just_now", "i_dont_know"])
@pytest.mark.parametrize(
    ("colour", "material"), [("Black", "PETG"), ("Jet black", "PETG"), ("Black", "PLA")]
)
def test_without_a_time_it_can_have_been_there_since_the_start(
    session: Session, colour: str, material: str, since_unknown: bool
) -> None:
    """The owner says that it is in the slot, so another name or material doesn't rule it out."""
    named = spool(session, "Named later", 192, colour=colour, material=material)
    clip = start_clip(session)
    weigh_scale(session, named, 372, WEIGHED_DURING)
    name_now(session, named, 1, NAMED, since_unknown=since_unknown)
    assert amount(session, named) == (172, True)

    done = finish(session, clip)
    assert_asks_what_came_after(session, done, used(named, 30), used(None, 0))

    confirm(session, done, used(named, 30, after_weigh_in_g=10), used(None, 0))
    assert amount(session, named) == (162, False)


@pytest.mark.parametrize(
    ("unknown_from", "weighed"),
    [("17:30", "17:55"), ("18:10", "17:55"), ("18:10", "18:08")],
    ids=["before_the_start", "before_both", "before_the_slot_was_unknown"],
)
def test_a_weighing_from_before_it_can_have_joined_was_before_the_print(
    session: Session, black_a: UUID, black_b: UUID, unknown_from: str, weighed: str
) -> None:
    """It can have joined once the print had started and nobody knew what was in the slot."""
    load(session, black_b, 1, at("08:05"))
    set_unknown(session, at(unknown_from))
    clip = start_clip(session)
    weigh_scale(session, black_a, 372, at(weighed))
    name_now(session, black_a, 1, NAMED)
    assert amount(session, black_a) == (172, False)

    confirm(session, finish(session, clip), used(black_a, 30), used(None, 0))
    assert amount(session, black_a) == (142, False)


def test_with_an_earlier_time_a_weighing_after_it_asks_what_came_after(
    session: Session, black_a: UUID
) -> None:
    clip = start_clip(session)
    weigh_scale(session, black_a, 372, WEIGHED_DURING)
    load(session, black_a, 1, at("18:10"))
    assert amount(session, black_a) == (172, True)

    done = finish(session, clip)
    assert_asks_what_came_after(session, done, used(black_a, 30), used(None, 0))

    confirm(session, done, used(black_a, 30, after_weigh_in_g=10), used(None, 0))
    assert amount(session, black_a) == (162, False)


def test_an_earlier_time_entered_after_just_now_counts(session: Session, black_a: UUID) -> None:
    start_clip(session)
    weigh_scale(session, black_a, 372, WEIGHED_DURING)
    name_now(session, black_a, 1, NAMED)
    assert amount(session, black_a) == (172, True)

    load(session, black_a, 1, at("18:13"))
    assert amount(session, black_a) == (172, False)


def test_a_slot_that_does_not_say_how_its_start_was_given_asks_too(
    session: Session, black_a: UUID
) -> None:
    clip = start_clip(session)
    weigh_scale(session, black_a, 372, WEIGHED_DURING)
    named = load(session, black_a, 1, at("18:13"))
    assert named.assignment is not None
    session.get_one(SlotInterval, named.assignment.id).start_given = None
    session.flush()

    assert amount(session, black_a) == (172, True)
    assert_asks_what_came_after(session, finish(session, clip), used(black_a, 30), used(None, 0))


# --- The owner corrects since when ----------------------------------------------------------------


def undo_newest(session: Session) -> UUID:
    """Returns the entry that puts it back."""
    [entry], _ = activity.list_events(session, ActivityFilter(actions=("slot.assigned",)), limit=1)
    undone = spools.undo(session, OWNER, entry.id)
    assert undone.event_id is not None

    return undone.event_id


def test_i_dont_know_after_an_earlier_time_asks_what_came_after(
    session: Session, black_a: UUID
) -> None:
    clip = start_clip(session)
    weigh_scale(session, black_a, 372, WEIGHED_DURING)
    load(session, black_a, 1, at("18:13"))
    assert amount(session, black_a) == (172, False)

    corrected = name_now(session, black_a, 1, at("18:20"), since_unknown=True)
    assert corrected.changed
    assert corrected.assignment.since_unknown
    [entry], _ = activity.list_events(session, ActivityFilter(actions=("slot.assigned",)), limit=1)
    assert entry.summary.endswith("to unknown.")
    assert amount(session, black_a) == (172, True)

    put_back = undo_newest(session)
    assert amount(session, black_a) == (172, False)
    spools.undo(session, OWNER, put_back)
    assert amount(session, black_a) == (172, True)

    done = finish(session, clip)
    assert_asks_what_came_after(session, done, used(black_a, 30), used(None, 0))
    confirm(session, done, used(black_a, 30, after_weigh_in_g=10), used(None, 0))
    assert amount(session, black_a) == (162, False)


@pytest.mark.parametrize("entered", ["18:15", "18:16"])
def test_an_equal_or_later_time_after_just_now_counts(
    session: Session, black_a: UUID, entered: str
) -> None:
    start_clip(session)
    weigh_scale(session, black_a, 372, WEIGHED_DURING)
    name_now(session, black_a, 1, NAMED)
    assert amount(session, black_a) == (172, True)

    corrected = load(session, black_a, 1, at(entered))
    assert corrected.changed
    assert corrected.assignment.loaded_from == at(entered)
    assert amount(session, black_a) == (172, False)

    put_back = undo_newest(session)
    assert amount(session, black_a) == (172, True)
    spools.undo(session, OWNER, put_back)
    assert amount(session, black_a) == (172, False)


def test_the_same_answer_or_just_now_again_changes_nothing(session: Session, black_a: UUID) -> None:
    load(session, black_a, 1, at("18:13"))
    assert not load(session, black_a, 1, at("18:13")).changed
    assert not name_now(session, black_a, 1, NAMED).changed

    assert name_now(session, black_a, 1, NAMED, since_unknown=True).changed
    assert not name_now(session, black_a, 1, at("18:20"), since_unknown=True).changed


@pytest.mark.parametrize("before", ["another_spool", "empty"])
@pytest.mark.parametrize("steps", [["18:13"], ["18:13", "18:05"], ["18:13", "18:16"]])
def test_what_was_in_the_slot_before_stayed_until_the_later_time(
    session: Session, black_a: UUID, black_b: UUID, before: str, steps: list[str]
) -> None:
    """As if the last answer had been given at once, so no part of the print is unknown."""
    earlier = black_b if before == "another_spool" else None
    load(session, earlier, 1, at("08:05"))
    clip = start_clip(session)

    for step in steps:
        load(session, black_a, 1, at(step))

    name_now(session, black_a, 1, at("18:20"), since_unknown=True)

    def seen() -> list[tuple[UUID | None, datetime | None]]:
        rows = spools.slots_during(session, PRINTER, at("08:00"), None)

        return [(row.spool_id, row.loaded_until) for row in rows]

    corrected = [(earlier, at("18:20")), (black_a, None)]
    assert seen() == corrected

    if earlier is not None:
        lines = spools.spools_of_print(session, clip.attempt_id)
        assert [line.spool_id for line in lines] == [black_b, black_a]

    put_back = undo_newest(session)
    assert seen() == [(earlier, at(steps[-1])), (black_a, None)]
    spools.undo(session, OWNER, put_back)
    assert seen() == corrected


def test_a_spool_that_went_to_another_slot_did_not_stay_longer(
    session: Session, black_a: UUID, black_b: UUID
) -> None:
    load(session, black_b, 1, at("08:05"))
    load(session, black_a, 1, at("18:13"))
    load(session, black_b, 2, at("18:14"))
    name_now(session, black_a, 1, at("18:20"), since_unknown=True)

    rows = spools.slots_during(session, PRINTER, at("08:00"), None)
    assert [(row.spool_id, row.channel, row.loaded_until) for row in rows] == [
        (black_b, 1, at("18:14")),
        (black_b, 2, None),
        (black_a, 1, None),
    ]


# --- An answer always counts ----------------------------------------------------------------------


@pytest.mark.parametrize("has_time", [False, True], ids=["just_now", "earlier"])
@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (WeighedWhen.BEFORE, (172, False)),
        (WeighedWhen.AFTER_START, (172, True)),
        (WeighedWhen.NOT_SURE, (192, True)),
    ],
)
def test_an_answer_counts_whatever_is_said_about_the_slot(
    session: Session,
    black_a: UUID,
    answer: WeighedWhen,
    expected: tuple[int, bool],
    has_time: bool,
) -> None:
    clip = start_clip(session)
    weigh_scale(session, black_a, 372, WEIGHED_DURING, answer, clip.attempt_id)

    if has_time:
        load(session, black_a, 1, at("18:13"))
    else:
        name_now(session, black_a, 1, NAMED)

    assert amount(session, black_a) == expected


# --- The line "Unknown spool" ---------------------------------------------------------------------


def test_the_other_spools_stay_held_until_the_unknown_spool_has_its_grams(
    session: Session, black_a: UUID, black_b: UUID
) -> None:
    clip = start_clip(session)
    name_now(session, black_a, 1, NAMED)
    assert free(session, black_b).new_plates_g == 0

    done = finish(session, clip)
    lines = spools.spools_of_print(session, clip.attempt_id)
    assert [line.spool_id for line in lines] == [black_a, None]

    confirm(session, done, used(black_a, 30), used(None, None))
    assert free(session, black_b).new_plates_g == 0

    confirm(session, done, used(black_a, 30), used(None, 0), corrects=1)
    assert free(session, black_b).new_plates_g == 158


def test_a_confirmation_without_the_unknown_spool_leaves_it_open(
    session: Session, black_a: UUID, black_b: UUID
) -> None:
    clip = start_clip(session)
    name_now(session, black_a, 1, NAMED)
    done = finish(session, clip)

    first = confirm(session, done, used(black_a, 30))
    assert not first.complete
    assert [(line.spool_id, line.grams) for line in first.lines] == [(black_a, 30), (None, None)]
    assert free(session, black_b).new_plates_g == 0

    # The same again, and other grams, don't answer it either.
    assert not confirm(session, done, used(black_a, 30)).changed
    confirm(session, done, used(black_a, 25), corrects=1)
    assert free(session, black_b).new_plates_g == 0

    assert confirm(session, done, used(black_a, 25), used(None, 0), corrects=2).complete
    assert free(session, black_b).new_plates_g == 158


def test_the_same_confirmation_again_is_a_repeat_after_the_slot_became_known(
    session: Session, black_a: UUID
) -> None:
    clip = start_clip(session)
    name_now(session, black_a, 1, NAMED)
    done = finish(session, clip)
    confirm(session, done, used(black_a, 30))
    load(session, black_a, 1, at("18:00"))

    assert not confirm(session, done, used(black_a, 30)).changed


def test_choosing_the_spool_answers_for_the_unknown_one(
    session: Session, black_a: UUID, black_b: UUID
) -> None:
    clip = start_clip(session)
    done = finish(session, clip)
    # Nobody named a spool in the slot: the only line was "Unknown spool".
    assert confirm(session, done, used(black_a, 30)).complete
    assert free(session, black_b).new_plates_g == 158

    other = start_clip(session)
    name_now(session, black_a, 1, NAMED)
    ended = finish(session, other)
    assert confirm(session, ended, used(black_a, 20), used(black_b, 10)).complete


def test_a_slot_that_was_unknown_all_along_stays_open_when_it_was_left_out(
    session: Session, black_a: UUID, black_b: UUID
) -> None:
    load(session, black_a, 1, at("08:05"))
    label = running(from_slot(1), from_slot(2))
    tell(session, label)
    done = finish(session, label)

    first = confirm(session, done, used(black_a, 9))
    assert not first.complete
    assert [(line.spool_id, line.channel, line.grams) for line in first.lines] == [
        (black_a, 1, 9),
        (None, 2, None),
    ]
    assert free(session, black_b).new_plates_g == 0

    assert confirm(session, done, used(black_a, 9), used(None, 0, 2), corrects=1).complete
    assert free(session, black_b).new_plates_g == 158


def test_the_spool_of_another_slot_can_be_the_unknown_one(
    session: Session, black_a: UUID, black_b: UUID
) -> None:
    load(session, black_a, 1, at("08:05"))
    load(session, black_b, 2, at("08:05"))
    label = running(from_slot(1), from_slot(2))
    tell(session, label)
    set_unknown(session, at("18:20"))
    done = finish(session, label)

    # Without its slot, the line of the spool in slot 2 says nothing about slot 1.
    loose = confirm(session, done, used(black_a, 7), used(black_b, 6, None))
    assert not loose.complete

    chosen = (used(black_a, 7), used(black_b, 2), used(black_b, 6, 2))
    assert confirm(session, done, *chosen, corrects=1).complete


def test_without_a_reported_slot_no_line_is_missing(session: Session, black_a: UUID) -> None:
    report = running(PrintUse(material="PETG", colour_name="Black"))
    tell(session, report)

    assert confirm(session, finish(session, report), used(black_a, 9, None)).complete


def test_a_line_with_a_slot_number_can_be_about_the_spool_holder(
    session: Session, black_a: UUID, black_b: UUID
) -> None:
    """The holder has no number, so a form that gives one still means it."""
    holder = PrintUse(material="PETG", colour_name="Black", slot_kind=SlotKind.EXTERNAL)
    chosen, half_told = running(holder), running(holder)
    tell(session, chosen)
    assert confirm(session, finish(session, chosen), used(black_b, 9, 1)).complete

    # Black A was in it for a part of the print, so its line says nothing about the rest.
    in_holder = SlotChange(PRINTER, SlotKind.EXTERNAL, None, black_a, NAMED)
    spools.assign_slot(session, OWNER, in_holder)
    tell(session, half_told)

    assert not confirm(session, finish(session, half_told), used(black_a, 9, 1)).complete


def test_a_line_without_a_slot_answers_for_one_unknown_slot(
    session: Session, black_a: UUID, black_b: UUID
) -> None:
    label = running(from_slot(1), from_slot(2))
    tell(session, label)
    done = finish(session, label)

    first = confirm(session, done, used(black_a, 9, None))
    assert not first.complete
    assert [line.spool_id for line in first.lines].count(None) == 1
    assert free(session, black_b).new_plates_g == 0

    # "Unknown spool" with 0 g and no slot says that there was no other spool at all.
    nothing_else = (used(black_a, 9, None), used(None, 0, None))
    assert confirm(session, done, *nothing_else, corrects=1).complete
