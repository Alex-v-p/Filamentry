"""A reservation is never a history entry of its own (D9, "A reservation").

The spools module hands the caller a note for the entry of the plan or the print.
"""

from collections.abc import Sequence
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityEvent, LinkedItem
from filamentry.activity.models import ActivityRecord
from filamentry.spools import service as spools
from filamentry.spools.contracts import ReservationLine, ReservationNote
from tests.test_activity_sentences_support import check_entry, the_entry
from tests.test_spools_support import PRINT_TIMES, add_spool, hold, reserve, settle, used

pytestmark = pytest.mark.postgres

ENCLOSURE = LinkedItem("model", uuid4(), "NAS enclosure")


@pytest.fixture
def black(session: Session) -> UUID:
    return add_spool(session)


@pytest.fixture
def white(session: Session) -> UUID:
    return add_spool(session, "White", 584, colour="White")


def _entry_count(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(ActivityRecord)) or 0


def _accept(
    session: Session,
    lines: Sequence[ReservationLine],
    release: Sequence[UUID] = (),
    models: Sequence[LinkedItem] = (),
) -> ReservationNote:
    return spools.replace_reservations(
        session, OWNER, release_runs=release, reserve=lines, models=models
    )


def _written(session: Session, note: ReservationNote, action: str = "test.noted") -> None:
    """As a caller would put the note into its own entry."""
    activity.record(
        session,
        ActivityEvent(
            actor=OWNER,
            action=action,
            target_type="test",
            target_id=None,
            sentence="Noted it",
            detail=note.detail,
            items=note.items,
            changes=dict(note.changes),
        ),
    )


def test_a_plan_writes_no_entry_and_its_note_has_a_sentence_for_each_spool(
    session: Session, black: UUID, white: UUID
) -> None:
    lines = [hold(white, uuid4(), 94) for _ in range(5)]
    lines += [hold(white, uuid4(), 95), hold(black, lines[0].planned_run_id, 8, 5, 2)]
    before = _entry_count(session)
    note = _accept(session, lines, models=[ENCLOSURE])

    assert _entry_count(session) == before
    _written(session, note)
    check_entry(
        the_entry(session, "test.noted"),
        reads="Noted it",
        under="Reserved 573 g: 8 g [Black B B-01] and 565 g [White W-01].",
        linked={black, white, ENCLOSURE.id, *(line.planned_run_id for line in lines)},
        own={
            white: ("You reserved 565 g", "For six plates of [NAS enclosure]"),
            black: ("You reserved 8 g", "For one plate of [NAS enclosure]"),
        },
    )


def test_a_new_plan_and_a_cancelled_one(session: Session, black: UUID, white: UUID) -> None:
    kept, old, new = hold(white, uuid4(), 100), hold(black, uuid4()), hold(black, uuid4(), 120)
    _accept(session, [kept, old])
    changed = _accept(session, [kept, new], release=[kept.planned_run_id, old.planned_run_id])
    cancelled = _accept(session, [], release=[kept.planned_run_id, new.planned_run_id])

    assert changed.changes == {"reserved_g": {"from": "250", "to": "220", "unit": "g"}}
    assert cancelled.changes == {"reserved_g": {"from": "220", "to": None, "unit": "g"}}
    _written(session, changed)
    check_entry(
        the_entry(session, "test.noted"),
        reads="Noted it",
        under="Reserved 250 g to 220 g.",
        own={black: ("You changed what is reserved from 150 g to 120 g", "For [Plate 06]")},
    )
    assert cancelled.detail is not None


def test_releasing_nothing_has_nothing_to_say(session: Session) -> None:
    assert _accept(session, [], release=[uuid4()]) == ReservationNote()


def test_a_print_that_ended_writes_no_entry(session: Session, black: UUID) -> None:
    run_id = uuid4()
    reserve(session, hold(black, run_id))
    before = _entry_count(session)
    spools.await_settlement(session, run_id, PRINT_TIMES)

    assert _entry_count(session) == before


@pytest.mark.parametrize("has_ended", [False, True])
def test_linking_a_print_with_unknown_grams_says_that_filament_stays(
    session: Session, black: UUID, has_ended: bool
) -> None:
    run_id, attempt_id = uuid4(), uuid4()
    reserve(session, hold(black, run_id, 100))

    if has_ended:
        spools.await_settlement(session, run_id, PRINT_TIMES)

    settle(session, attempt_id, [used(black, None)])
    before = _entry_count(session)
    note = spools.link_run(session, attempt_id, run_id)

    assert _entry_count(session) == before
    assert spools.link_run(session, attempt_id, run_id) == ReservationNote()
    _written(session, note)
    check_entry(
        the_entry(session, "test.noted"),
        reads="Noted it",
        under="100 g [Black B B-01] stays reserved, because what it used is unknown.",
        linked={black, run_id},
        own={black: ("", "Its 100 g stays reserved")},
    )


def test_ending_as_usual_is_not_mentioned_and_unlinking_says_what_comes_back(
    session: Session, black: UUID, white: UUID
) -> None:
    run_id, attempt_id = uuid4(), uuid4()
    reserve(session, hold(black, run_id, 100), hold(white, run_id, 9, 5, 2))
    settle(session, attempt_id, [used(black, 44)])
    closed = spools.link_run(session, attempt_id, run_id)
    restored = spools.unlink_run(session, attempt_id, run_id)

    assert closed.detail is None
    _written(session, closed)
    check_entry(
        the_entry(session, "test.noted"),
        reads="Noted it",
        linked={black, white, run_id},
        own={white: ("", "Not used. Its 9 g is free again")},
    )
    activity_before = _entry_count(session)
    assert spools.unlink_run(session, attempt_id, run_id) == ReservationNote()
    assert _entry_count(session) == activity_before
    _written(session, restored, "test.restored")
    check_entry(
        the_entry(session, "test.restored"),
        reads="Noted it",
        under="100 g [Black B B-01] and 9 g [White W-01] are reserved again.",
        linked={black, white, run_id},
        own={
            black: ("", "Its 100 g is reserved again"),
            white: ("", "Its 9 g is reserved again"),
        },
    )


@pytest.mark.parametrize("grams_used", [None, 44], ids=["unknown grams", "not confirmed"])
def test_unlinking_a_print_whose_filament_stayed_says_nothing_about_it(
    session: Session, black: UUID, grams_used: int | None
) -> None:
    run_id, attempt_id = uuid4(), uuid4()
    reserve(session, hold(black, run_id, 100))
    spools.await_settlement(session, run_id, PRINT_TIMES)

    if grams_used is None:
        settle(session, attempt_id, [used(black, None)])

    spools.link_run(session, attempt_id, run_id)
    restored = spools.unlink_run(session, attempt_id, run_id)

    assert restored.detail is None
    _written(session, restored)
    check_entry(
        the_entry(session, "test.noted"),
        reads="Noted it",
        linked={black, run_id},
        own={},
    )


def test_matching_the_run_of_an_already_confirmed_print_returns_the_note(
    session: Session, black: UUID
) -> None:
    run_id, attempt_id = uuid4(), uuid4()
    reserve(session, hold(black, run_id, 100))
    settle(session, attempt_id, [used(black, None)])
    result = settle(session, attempt_id, [used(black, None)], run_id=run_id)

    assert not result.changed
    assert result.reservations.detail is not None
