"""A spool that is named in a slot while a print runs, after it was weighed (D4, "Spool changed in
the middle of a print" and criterion 53).

Clip prints from slot 1 from 18:01. A spool that held 192 g is weighed at 172 g at 18:12 and named
in slot 1 at 18:15. The print took 30 g.
"""

from datetime import datetime
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.spools import service as spools
from filamentry.spools.administration import WeighedWhen
from filamentry.spools.contracts import SlotChange, SlotKind, UsageLine
from filamentry.spools.models import SlotInterval
from filamentry.spools.print_contracts import PrintReport
from tests.test_spools_shelf_support import (
    PRINTER,
    WEIGHED_DURING,
    at,
    confirm,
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
