"""What the history says about what the owner does with a print: one entry per change (I272, D9)."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import (
    OWNER,
    ActivityEntry,
    ActivityResult,
    ActorType,
    UndoAvailability,
)
from filamentry.core.database import unit_of_work
from filamentry.library import service as library
from filamentry.library.contracts import FitNote, FitResult
from filamentry.library.revisions import local_today
from filamentry.printer import history_record_text, history_text
from filamentry.spools import service as spools
from filamentry.spools.administration import SpoolDescription
from tests.test_library_history_models import save
from tests.test_printer_fixes_support import (
    black_b,
    confirm,
    line,
    log_print,
    plates,
    shown,
    white,
)
from tests.test_printer_history_support import (
    Comb,
    Enclosure,
    add_photo,
    change,
    comb,
    counts,
    enclosure,
    history_of,
    last_of,
    own_texts,
    reads,
)
from tests.test_printer_support import Others
from tests.test_spools_support import hold, reserve

pytestmark = pytest.mark.postgres
__all__ = ["black_b", "comb", "enclosure", "plates", "white"]

type Factory = sessionmaker[Session]


def _reserved_run(factory: Factory, spool_id: UUID) -> UUID:
    run_id = uuid4()

    with unit_of_work(factory) as session:
        reserve(session, hold(spool_id, run_id))

    return run_id


def _print_entries(factory: Factory, attempt: dict[str, Any]) -> list[ActivityEntry]:
    """Without those of a reservation, which the spools module still writes by itself."""
    return [
        entry
        for entry in history_of(factory, attempt)
        if not entry.action.startswith("reservation.")
    ]


# --- Logging --------------------------------------------------------------------------------------


def test_a_logged_print_is_one_entry_under_its_model_part_and_revision(
    client: TestClient, session_factory: Factory, comb: Comb
) -> None:
    [added] = [
        entry
        for entry in history_of(session_factory, comb.revision)
        if entry.action == "revision.added"
    ]
    assert added.undo.availability is UndoAvailability.POSSIBLE

    attempt = log_print(client, plate_id=str(comb.plate))
    [entry] = history_of(session_factory, attempt)
    part = next(item for item in entry.items if item.kind == "part")

    assert reads(entry) == (
        "Logged a print of [Cable comb], revision a",
        "Good. Grams unknown.",
    )
    assert own_texts(entry) == {
        UUID(attempt["id"]): ("You logged it", "Good. Grams unknown."),
        comb.model: ("You logged a print, revision a", "Good. Grams unknown."),
    }
    assert {comb.model, comb.revision, comb.plate, part.id} <= {item.id for item in entry.items}
    assert entry.undo.reason == "not_offered"

    # The revision is used now, so adding it can't be taken back any more.
    [added] = [one for one in history_of(session_factory, comb.revision) if one.id == added.id]
    assert added.undo.reason == "printed"


def test_a_print_with_only_a_name_and_one_from_before_the_app(
    client: TestClient, session_factory: Factory, plates: Others
) -> None:
    named = log_print(client, name="Hook <b>")
    imported = log_print(client, name="Old hook", imported=True, history_grams="22")

    assert reads(last_of(session_factory, named))[0] == "Logged the print [Hook <b>]"
    assert reads(last_of(session_factory, imported))[1] == "Good. 22 g."


def test_marking_a_plate_as_started_can_be_undone_until_it_has_a_result(
    client: TestClient, session_factory: Factory, comb: Comb
) -> None:
    attempt = log_print(
        client, plate_id=str(comb.plate), status="started", ended_at=None, started_at=None
    )
    [started] = history_of(session_factory, attempt)

    assert reads(started)[0] == "Marked [plate 1] of [Cable comb] as started"
    assert started.undo.availability is UndoAvailability.POSSIBLE

    confirm(client, attempt, outcome="failed")

    assert history_of(session_factory, attempt)[0].undo.reason == "changed_since"


# --- Saving the result ----------------------------------------------------------------------------


def test_a_result_with_grams_and_a_fit_is_one_entry_for_print_model_and_spool(
    client: TestClient, session_factory: Factory, comb: Comb, black_b: UUID
) -> None:
    attempt = log_print(client, plate_id=str(comb.plate))
    form: dict[str, Any] = {
        "lines": [line(black_b, "12.7")],
        "contents": [counts(comb.revision, 3, 0, "fit_confirmed")],
    }
    saved = confirm(client, attempt, **form).json()
    # The same again, with a new key.
    assert shown(confirm(client, saved, **form).json()) == shown(saved)
    _, entry = history_of(session_factory, attempt)

    assert reads(entry) == (
        "Saved the result of [Cable comb], revision a",
        "Printed, fits. 12.7 g of [Black B B-01] used.",
    )
    assert own_texts(entry) == {
        UUID(attempt["id"]): ("You saved the result", ""),
        comb.model: ("You saved the result, revision a", ""),
        black_b: ("You saved the result of [Cable comb], revision a", "12.7 g used"),
    }
    assert entry.changes["contents"]["to"][str(comb.revision)]["good"] == 3
    # The fit is in the print's entry, not in a second one of the library.
    assert last_of(session_factory, comb.model).id == entry.id

    with session_factory() as session:
        assert library.revision_refs(session, [comb.revision])[comb.revision].is_proven


def test_a_result_without_grams_says_what_stays_reserved(
    client: TestClient, session_factory: Factory, comb: Comb, black_b: UUID
) -> None:
    run_id = _reserved_run(session_factory, black_b)
    attempt = log_print(client, plate_id=str(comb.plate), planned_run_id=str(run_id))
    confirm(client, attempt, contents=[counts(comb.revision, 2, 1)])
    entry = _print_entries(session_factory, attempt)[-1]

    assert reads(entry)[1] == (
        "Partly good. Grams unknown. 150 g [Black B B-01] stays reserved, because what it used is"
        " unknown."
    )
    assert own_texts(entry)[black_b] == (
        "You saved the result of [Cable comb], revision a",
        "Its 150 g stays reserved",
    )
    assert run_id in {item.id for item in entry.items}


def test_the_result_of_a_plate_names_the_plate_and_every_part_with_a_fit(
    client: TestClient, session_factory: Factory, enclosure: Enclosure, black_b: UUID
) -> None:
    attempt = log_print(client, plate_id=str(enclosure.plate))
    answers = [
        counts(enclosure.rail, 2, 0, "fit_confirmed"),
        counts(enclosure.frame, 0, 1, "poor_fit"),
    ]
    saved = confirm(client, attempt, lines=[line(black_b, "30")], contents=answers).json()
    entry = last_of(session_factory, attempt)

    assert reads(entry) == (
        "Saved the result of [plate 05] of [NAS enclosure]",
        "Partly good. [Rail]: Fits. [Frame]: Poor fit. 30 g of [Black B B-01] used.",
    )
    assert own_texts(entry)[enclosure.model][0] == "You saved the result of [plate 05]"

    fixed = [answers[0], counts(enclosure.frame, 1, 0, "fit_confirmed")]
    confirm(client, saved, contents=fixed)

    assert reads(last_of(session_factory, attempt)) == (
        "Corrected the print of [plate 05] of [NAS enclosure]",
        "Partly good to Good. [Frame]: good pieces 0 to 1. [Frame]: Poor fit to Fits.",
    )


def test_a_fit_ends_the_undo_of_an_older_verdict(
    client: TestClient, session_factory: Factory, comb: Comb
) -> None:
    attempt = log_print(client, plate_id=str(comb.plate))

    with unit_of_work(session_factory) as session:
        note = FitNote(comb.revision, FitResult.POOR_FIT, None, local_today())
        library.record_fit(session, OWNER, note)

    confirm(client, attempt, contents=[counts(comb.revision, 3, 0, "fit_confirmed")])
    verdicts = [
        entry
        for entry in history_of(session_factory, comb.model)
        if entry.action == "revision.fit_recorded"
    ]

    assert len(verdicts) == 1
    assert verdicts[0].undo.reason == "changed_since"


# --- Changing it later ----------------------------------------------------------------------------


def test_a_correction_says_old_to_new_and_points_to_the_result(
    client: TestClient, session_factory: Factory, comb: Comb, black_b: UUID
) -> None:
    attempt = log_print(client, plate_id=str(comb.plate))
    saved = confirm(client, attempt, outcome="succeeded", elapsed_s=3600).json()
    corrected = confirm(client, saved, outcome="failed", elapsed_s=5400, notes="Warped").json()
    first, correction = history_of(session_factory, attempt)[-2:]

    assert reads(first)[0].startswith("Saved the result of")
    assert reads(correction) == (
        "Corrected the print of [Cable comb]",
        'Good to Failed. Print time 1 h to 1 h 30 min. Note none to "Warped".',
    )
    assert own_texts(correction)[UUID(attempt["id"])][0] == "You corrected it"
    assert (first.result, correction.corrects_event_id) == (ActivityResult.CORRECTED, first.id)

    # Grams, an outcome and a count in one form: one entry, with everything in it.
    grams = [line(black_b, "22")]
    with_grams = confirm(client, corrected, lines=grams).json()
    confirm(
        client,
        with_grams,
        outcome="succeeded",
        lines=[line(black_b, "24")],
        contents=[counts(comb.revision, 3, 0)],
        corrects=1,
    )

    assert reads(last_of(session_factory, attempt)) == (
        "Corrected the print of [Cable comb]",
        "Failed to Good. Good pieces unknown to 3. 22 g to 24 g.",
    )
    assert len(history_of(session_factory, attempt)) == 5


def test_a_piece_marked_as_failed_later_can_be_undone(
    client: TestClient, session_factory: Factory, comb: Comb, black_b: UUID
) -> None:
    attempt = log_print(client, plate_id=str(comb.plate))
    grams = [line(black_b, "22")]
    saved = confirm(client, attempt, lines=grams, contents=[counts(comb.revision, 3, 0)]).json()
    marked = confirm(client, saved, lines=grams, contents=[counts(comb.revision, 2, 1)]).json()
    entry = last_of(session_factory, attempt)

    assert reads(entry) == ("Marked 1 [Cable comb] as failed", "Good pieces 3 to 2.")
    assert black_b in {item.id for item in entry.items}
    assert entry.undo.availability is UndoAvailability.POSSIBLE

    confirm(client, marked, contents=[counts(comb.revision, 3, 0)])
    *_, earlier, latest = history_of(session_factory, attempt)

    assert reads(latest) == ("Marked 1 [Cable comb] as good", "Good pieces 2 to 3.")
    assert earlier.undo.reason == "changed_since"


def test_a_note_and_a_photo_have_sentences_of_their_own(
    client: TestClient, session_factory: Factory, comb: Comb
) -> None:
    attempt = log_print(client, plate_id=str(comb.plate))
    noted = confirm(client, attempt, notes="Stringing").json()
    changed = confirm(client, noted, notes="No stringing").json()
    pictured = add_photo(client, changed)
    add_photo(client, pictured)
    removed = confirm(client, pictured, notes=" ").json()

    assert removed["notes"] is None
    assert [reads(entry) for entry in history_of(session_factory, attempt)[1:]] == [
        ("Added a note to the print of [Cable comb]", ""),
        ("Changed the note of the print of [Cable comb]", '"Stringing" to "No stringing".'),
        ("Added a photo to the print of [Cable comb]", ""),
        ("Removed the note of the print of [Cable comb]", ""),
    ]
    # A note alone was not the result yet.
    confirm(client, removed, outcome="succeeded")
    assert reads(last_of(session_factory, attempt))[0].startswith("Saved the result of")


def test_what_was_on_the_plate_is_old_to_new(
    client: TestClient, session_factory: Factory, enclosure: Enclosure
) -> None:
    attempt = log_print(client, plate_id=str(enclosure.plate))
    contents = [{"revision_id": str(enclosure.rail), "copies": 3}]
    changed = change(client, attempt, "contents", contents=contents)
    change(client, changed, "contents", contents=contents)
    entry = last_of(session_factory, attempt)

    assert len(history_of(session_factory, attempt)) == 2
    assert reads(entry)[0] == (
        "Changed what was on the plate of the print of [plate 05] of [NAS enclosure]"
    )
    before, after = reads(entry)[1].split(" to ")
    assert set(before.split(" and ")) == {"2 [Rail]", "1 [Frame]"}
    assert after == "3 [Rail]."


# --- Linking and merging --------------------------------------------------------------------------


def test_linking_and_unlinking_say_when_filament_stays_or_comes_back(
    client: TestClient, session_factory: Factory, comb: Comb, black_b: UUID, white: UUID
) -> None:
    run_id = uuid4()

    with unit_of_work(session_factory) as session:
        reserve(session, hold(black_b, run_id), hold(white, run_id, 9, 5, 2))

    named = log_print(client, name="comb.gcode")
    settled = confirm(client, named, lines=[line(black_b, "5")]).json()
    link: dict[str, Any] = {"plate_id": str(comb.plate), "planned_run_id": str(run_id)}
    linked = change(client, settled, "match", **link)
    assert shown(change(client, linked, "match", **link)) == shown(linked)
    entry = _print_entries(session_factory, named)[-1]

    # The reservation ended as usual, so that isn't mentioned.
    assert reads(entry) == ("Linked the print [comb.gcode] to [Cable comb]", "")
    assert own_texts(entry)[UUID(named["id"])][0] == "You linked it to [Cable comb]"
    assert own_texts(entry)[white][1] == "Not used. Its 9 g is free again"

    change(client, linked, "match/undo")
    *_, first, unlinked = _print_entries(session_factory, named)

    assert reads(unlinked) == (
        "Unlinked the print [comb.gcode] from [Cable comb]",
        "150 g [Black B B-01] and 9 g [White B-02] are reserved again.",
    )
    assert own_texts(unlinked)[black_b] == (
        "You unlinked the print [comb.gcode] from [Cable comb]",
        "Its 150 g is reserved again",
    )
    assert (first.id, first.undo.reason) == (entry.id, "changed_since")


def test_a_print_of_nothing_in_the_library(
    client: TestClient, session_factory: Factory, plates: Others
) -> None:
    attempt = log_print(client, name="Clip")
    outside = change(client, attempt, "match", not_in_library=True)
    change(client, outside, "match/undo")

    assert [reads(entry)[0] for entry in history_of(session_factory, attempt)[1:]] == [
        "Kept the print [Clip] without a model",
        "Opened the question about the model of the print [Clip] again",
    ]


# --- Entries stay as they are --------------------------------------


def _other_words(*_: object, **__: object) -> history_text.Words:
    return history_text.Words("Something else")


@pytest.mark.parametrize("change_name", ["rename", "wording"])
def test_an_entry_reads_the_same_after_a_rename_and_after_new_wording(
    client: TestClient,
    session_factory: Factory,
    comb: Comb,
    black_b: UUID,
    monkeypatch: pytest.MonkeyPatch,
    change_name: str,
) -> None:
    attempt = log_print(client, plate_id=str(comb.plate))
    confirm(client, attempt, lines=[line(black_b, "12.7")])
    before = history_of(session_factory, attempt)

    if change_name == "rename":
        with unit_of_work(session_factory) as session:
            save(session, comb.model, name="Other comb")
            description = SpoolDescription("Night", "PETG", "Black")
            spools.update_spool(session, OWNER, black_b, description, version_read=1)
    else:
        monkeypatch.setattr(history_record_text, "print_logged", _other_words)
        monkeypatch.setattr(history_text, "confirmed_with_grams", _other_words)

    after = history_of(session_factory, attempt)

    assert [(one.sentence, one.detail, one.items) for one in after] == [
        (one.sentence, one.detail, one.items) for one in before
    ]
    assert all(entry.actor_type is ActorType.OWNER and not entry.sample for entry in after)
