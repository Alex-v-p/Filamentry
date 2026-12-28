"""What the history says about adding, weighing, correcting and describing a spool (D9)."""

from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    OWNER,
    ActivityEntry,
    ActivityEvent,
    ActivityFilter,
    ActivityResult,
    UndoAvailability,
)
from filamentry.activity.sentences import moment
from filamentry.core.clock import utc_now
from filamentry.spools import history_text
from filamentry.spools import service as spools
from filamentry.spools.administration import (
    EntryKind,
    NewAdjustment,
    NewReading,
    NewSpool,
    SpoolDescription,
)
from tests.test_activity_sentences_support import check_entry, the_entry
from tests.test_spools_support import (
    AFTER_PRINT,
    WEIGHED_AT,
    add_spool,
    correct_amount,
    grams,
    weigh,
)

pytestmark = pytest.mark.postgres

WHITE = SpoolDescription(label="White", material="PETG", colour_name="White")


@pytest.fixture
def white(session: Session) -> UUID:
    """202 g of empty spool and 584 g on it, never weighed since."""
    return spools.add_spool(
        session, OWNER, NewSpool(WHITE, NewReading(gross_g=grams(786), tare_g=grams(202)))
    )


def _describe(session: Session, spool_id: UUID, description: SpoolDescription) -> None:
    version = spools.get_spool(session, spool_id).version
    spools.update_spool(session, OWNER, spool_id, description, version_read=version)


def _again(session: Session, entry: ActivityEntry) -> ActivityEntry:
    return activity.get_event(session, entry.id)


# --- Adding and weighing ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("reading", "under"),
    [
        (
            NewReading(gross_g=grams(786), tare_g=grams(202)),
            "PETG, white. 786 g on the scale, 584 g left.",
        ),
        (NewReading(rough_net_g=grams(400)), "PETG, white. About 400 g left."),
        (None, "PETG, white. Unknown how much is left."),
    ],
)
def test_adding_a_spool(session: Session, reading: NewReading | None, under: str) -> None:
    spool_id = spools.add_spool(session, OWNER, NewSpool(WHITE, reading))

    check_entry(
        the_entry(session, "spool.added"),
        reads="Added [White W-01]",
        under=under,
        linked={spool_id},
        own={spool_id: ("You added it", "")},
    )


def test_weighing_tells_the_measurement_and_not_the_difference(
    session: Session, white: UUID
) -> None:
    spools.record_reading(session, OWNER, white, NewReading(gross_g=grams("768.25")))
    entry = the_entry(session, "spool.weighed")

    check_entry(
        entry,
        reads="Weighed [White W-01]",
        under="768.25 g on the scale, 566.25 g left.",
        linked={white},
        own={white: ("You weighed it", "768.25 g on the scale")},
    )
    assert entry.changes["net_g"] == {"from": "584", "to": "566.25", "unit": "g"}


def test_a_late_weighing_says_when_it_was_and_that_a_newer_one_counts(session: Session) -> None:
    black = add_spool(session)
    weigh(session, black, 300, AFTER_PRINT)
    first = the_entry(session, "spool.weighed")
    weigh(session, black, 320, WEIGHED_AT)
    [late, _], _ = activity.list_events(
        session, ActivityFilter(actions=("spool.weighed",)), limit=5
    )

    assert late.summary.splitlines()[1] == (
        "320 g on the scale, 119 g left. Not counted: a newer amount counts."
        f" Weighed on {moment(WEIGHED_AT)}."
    )

    # It is no anchor, so it can't be taken back and leaves the counted weighing alone.
    assert late.undo.reason == "newer_weighing"
    assert _again(session, first).undo.availability is UndoAvailability.POSSIBLE


def test_a_late_rough_amount_is_not_counted_either(session: Session) -> None:
    black = add_spool(session)
    weigh(session, black, 300, AFTER_PRINT)
    late = NewReading(rough_net_g=grams(120), measured_at=WEIGHED_AT)
    spools.record_reading(session, OWNER, black, late)

    assert the_entry(session, "spool.amount_estimated").summary.splitlines()[1] == (
        f"About 120 g. Not counted: a newer amount counts. On {moment(WEIGHED_AT)}."
    )


def test_a_rough_amount_goes_from_unknown_to_about(session: Session) -> None:
    spool_id = spools.add_spool(session, OWNER, NewSpool(WHITE))
    spools.record_reading(session, OWNER, spool_id, NewReading(rough_net_g=grams(1400)))
    entry = the_entry(session, "spool.amount_estimated")

    check_entry(
        entry,
        reads="Entered a rough amount for [White W-01]",
        under="Unknown to about 1,400 g.",
        linked={spool_id},
        own={spool_id: ("You entered a rough amount", "")},
    )
    assert entry.changes["net_g"]["from"] is None


# --- Changes by hand ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "change", "reads", "under", "own"),
    [
        (
            EntryKind.DISPOSAL,
            20,
            "Threw away 20 g of [White W-01]",
            '584 g to 564 g left. "Tangled end"',
            "You threw away 20 g of it",
        ),
        (
            EntryKind.RECEIPT,
            "12.5",
            "Added 12.5 g to [White W-01]",
            '584 g to 596.5 g left. "Tangled end"',
            "You added 12.5 g to it",
        ),
    ],
)
def test_changes_by_hand(
    session: Session,
    white: UUID,
    kind: EntryKind,
    change: str | int,
    reads: str,
    under: str,
    own: str,
) -> None:
    spools.adjust_spool(session, OWNER, white, NewAdjustment(kind, grams(change), "Tangled end"))

    check_entry(
        the_entry(session, "ledger.adjusted"),
        reads=reads,
        under=under,
        linked={white},
        own={white: (own, "")},
    )


def test_a_corrected_amount(session: Session, white: UUID) -> None:
    correct_amount(session, white, 566, note="Tangled end")

    check_entry(
        the_entry(session, "ledger.adjusted"),
        reads="Corrected the amount of [White W-01]",
        under='584 g to 566 g. "Tangled end"',
        linked={white},
        own={white: ("You corrected the amount", "")},
    )


def test_a_weighing_can_be_undone_until_the_amount_is_set_again(
    session: Session, white: UUID
) -> None:
    spools.record_reading(session, OWNER, white, NewReading(gross_g=grams(768)))
    weighed = the_entry(session, "spool.weighed")

    # Filament thrown away comes off the weighing and does not replace it.
    disposal = NewAdjustment(EntryKind.DISPOSAL, grams(6), "Tangled end")
    spools.adjust_spool(session, OWNER, white, disposal)
    assert _again(session, weighed).undo.availability is UndoAvailability.POSSIBLE

    correct_amount(session, white, 18, note="Counted again")
    corrected = _again(session, weighed)

    assert corrected.result is ActivityResult.CORRECTED
    assert corrected.undo.reason == "newer_weighing"


def test_the_empty_weight_names_the_weighing_it_corrects(session: Session, white: UUID) -> None:
    spools.record_reading(session, OWNER, white, NewReading(gross_g=grams(786), tare_g=grams(220)))
    weighed = the_entry(session, "spool.weighed")
    spools.correct_tare(session, OWNER, white, grams(202))
    entry = the_entry(session, "spool.tare_corrected")

    check_entry(
        entry,
        reads="Corrected the empty spool weight of [White W-01]",
        under="Empty spool 220 g to 202 g. Filament left 566 g to 584 g. Corrects 2 weighings.",
        linked={white},
        own={white: ("You corrected the empty weight", "566 g to 584 g left")},
    )
    assert entry.corrects_event_id == weighed.id
    assert _again(session, weighed).undo.reason == "corrected"
    assert entry.undo.availability is UndoAvailability.POSSIBLE

    # Until something newer is saved (D4).
    spools.record_reading(session, OWNER, white, NewReading(gross_g=grams(700)))
    assert _again(session, entry).undo.reason == "newer_weighing"


def test_the_empty_weight_names_the_day_of_an_older_weighing(session: Session) -> None:
    black = add_spool(session)
    spools.correct_tare(session, OWNER, black, grams(200))

    assert the_entry(session, "spool.tare_corrected").summary.endswith(
        f"Corrects the weighing of {moment(WEIGHED_AT)}."
    )


def test_several_weighings_are_counted(session: Session) -> None:
    black = add_spool(session)
    weigh(session, black, 300, AFTER_PRINT)
    spools.correct_tare(session, OWNER, black, grams(200))

    assert the_entry(session, "spool.tare_corrected").summary.endswith(
        "Empty spool 201 g to 200 g. Filament left 99 g to 100 g. Corrects 2 weighings."
    )


def test_a_first_empty_weight_changes_no_amount(session: Session) -> None:
    spool_id = spools.add_spool(session, OWNER, NewSpool(WHITE))
    spools.correct_tare(session, OWNER, spool_id, grams(202))
    spools.correct_tare(session, OWNER, spool_id, grams(202))

    check_entry(
        the_entry(session, "spool.tare_corrected"),
        reads="Entered the empty spool weight of [White W-01]",
        under="Empty spool unknown to 202 g.",
        own={spool_id: ("You entered the empty weight", "")},
    )


# --- Describing ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("description", "reads", "under", "own"),
    [
        (
            SpoolDescription("Snow", "PETG", "White"),
            "Renamed **White** to [Snow W-01]",
            "",
            "You renamed it from **White**",
        ),
        (
            SpoolDescription("White", "PETG", "White", price=Decimal("22.50")),
            "Changed the price of [White W-01]",
            "Unknown to € 22.50.",
            "You changed the price",
        ),
        (
            SpoolDescription("White", "PETG", "Ivory", "#fffff0"),
            "Changed the colour of [White W-01]",
            "White to Ivory.",
            "You changed the colour",
        ),
        (
            SpoolDescription("White", "PETG", "White", notes="Keep it dry."),
            "Added a note to [White W-01]",
            '"Keep it dry."',
            "You added a note",
        ),
        (
            SpoolDescription("White", "PLA", "White", bought_net_g=Decimal(1000)),
            "Changed 2 details of [White W-01]",
            "Material PETG to PLA. Full weight unknown to 1,000 g.",
            "You changed 2 details",
        ),
    ],
)
def test_changed_details(
    session: Session, white: UUID, description: SpoolDescription, reads: str, under: str, own: str
) -> None:
    _describe(session, white, description)
    _describe(session, white, description)

    check_entry(
        the_entry(session, "spool.updated"),
        reads=reads,
        under=under,
        linked={white},
        own={white: (own, "")},
    )


def test_the_old_value_keeps_its_small_letter(session: Session, white: UUID) -> None:
    """The names are the owner's own text; only "unknown" gets a capital."""
    for brand in ("eSUN", "Polymaker", None):
        _describe(session, white, SpoolDescription("White", "PETG", "White", brand=brand))

    entries, _ = activity.list_events(session, ActivityFilter(actions=("spool.updated",)), limit=5)

    assert [entry.summary.splitlines()[1] for entry in reversed(entries)] == [
        "Unknown to eSUN.",
        "eSUN to Polymaker.",
        "Polymaker to unknown.",
    ]


def test_only_a_change_of_the_same_detail_ends_the_undo(session: Session, white: UUID) -> None:
    _describe(session, white, SpoolDescription("Snow", "PETG", "White"))
    [renamed], _ = activity.list_events(
        session, ActivityFilter(actions=("spool.updated",)), limit=5
    )
    _describe(session, white, SpoolDescription("Snow", "PLA", "White"))
    assert _again(session, renamed).undo.availability is UndoAvailability.POSSIBLE

    _describe(session, white, SpoolDescription("Ice", "PLA", "White"))
    assert _again(session, renamed).undo.reason == "changed_since"


def test_used_up_and_in_use_again(session: Session, white: UUID) -> None:
    spools.retire_spool(session, OWNER, white)
    spools.retire_spool(session, OWNER, white)
    used_up = the_entry(session, "spool.retired")
    spools.restore_spool(session, OWNER, white)
    spools.restore_spool(session, OWNER, white)

    check_entry(
        used_up,
        reads="Marked [White W-01] as used up",
        under="584 g left.",
        linked={white},
        own={white: ("You marked it as used up", "")},
    )
    check_entry(
        the_entry(session, "spool.restored"),
        reads="Took [White W-01] into use again",
        under="584 g left.",
        linked={white},
        own={white: ("You took it into use again", "")},
    )
    assert used_up.undo.availability is UndoAvailability.POSSIBLE
    assert _again(session, used_up).undo.reason == "changed_since"


# --- Entries are never rewritten ----------------------------------------------------------------


def test_an_entry_reads_the_same_after_a_rename_and_after_new_wording(
    session: Session, white: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    spools.record_reading(session, OWNER, white, NewReading(gross_g=grams(768)))
    before = the_entry(session, "spool.weighed")

    _describe(session, white, SpoolDescription("Snow", "PETG", "White"))
    spools.retire_spool(session, OWNER, white)
    monkeypatch.setattr(
        history_text, "spool_weighed", lambda *_: history_text.Words(sentence="Something else")
    )
    after = the_entry(session, "spool.weighed")

    assert (after.sentence, after.detail, after.items) == (
        before.sentence,
        before.detail,
        before.items,
    )
    check_entry(
        after,
        reads="Weighed [White W-01]",
        under="768 g on the scale, 566 g left.",
        own={white: ("You weighed it", "768 g on the scale")},
    )


def test_an_undo_is_told_about_the_same_spool(session: Session, white: UUID) -> None:
    """The undo itself comes later; its words and rule already follow from the entry."""
    spools.record_reading(session, OWNER, white, NewReading(gross_g=grams(768)))
    weighed = the_entry(session, "spool.weighed")
    words = activity.undo_text(session, weighed.id)
    activity.record(
        session,
        ActivityEvent(
            OWNER,
            "spool.weighing_undone",
            "spool",
            white,
            sentence=words.sentence,
            detail=words.detail,
            undoes_event_id=weighed.id,
        ),
    )

    assert _again(session, weighed).result is ActivityResult.UNDONE
    check_entry(
        the_entry(session, "spool.weighing_undone"),
        reads="Undid: Weighed [White W-01]",
        under=f"Undoes the entry of {moment(utc_now())}.",
        linked={white},
    )


def test_undoing_a_first_rough_amount_says_the_amount_left_is_unknown(session: Session) -> None:
    spool = spools.add_spool(session, OWNER, NewSpool(WHITE, None))
    spools.record_reading(session, OWNER, spool, NewReading(rough_net_g=grams(400)))

    estimated = the_entry(session, "spool.amount_estimated")
    spools.undo(session, OWNER, estimated.id)

    undone = the_entry(session, "spool.undone")
    assert "unknown how much is left. Before, 400 g." in "".join(
        part.plain for part in undone.detail
    )
