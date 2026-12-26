"""What the history says about changes of one model, and that no change is written twice."""

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from io import BytesIO
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    APP,
    OWNER,
    ActivityEntry,
    ActivityFilter,
    ActivityOutcome,
    UndoAvailability,
)
from filamentry.core.database import unit_of_work
from filamentry.library import history_text
from filamentry.library import service as library
from filamentry.library.contracts import FileRole, NewModel, NewModelFile
from filamentry.library.history_text import Words
from filamentry.library.views import model_detail
from tests.test_activity_sentences_support import check_entry, the_entry, written_out
from tests.test_library_parts import wait_until_blocked

pytestmark = pytest.mark.postgres


@pytest.fixture
def comb(session: Session) -> UUID:
    return library.create_model(session, OWNER, NewModel("Cable comb")).model_id


def entries_of(session: Session, item_id: UUID) -> list[ActivityEntry]:
    """What is found when the owner asks for the history of one thing, newest first."""
    entries, _ = activity.list_events(session, ActivityFilter(item_ids=(item_id,)), limit=100)

    return entries


def save(
    session: Session,
    model_id: UUID,
    *,
    aliases: Sequence[str] | None = None,
    collections: Sequence[str] | None = None,
    **values: Any,
) -> None:
    """Saves the edit form with only these fields changed."""
    now = model_detail(session, model_id)
    details = library.ModelDetails(
        name=now.name,
        description=now.description,
        creator=now.creator,
        origin=now.origin,
        licence=now.licence,
        attribution=now.attribution,
        notes=now.notes,
    )
    library.update_model(
        session,
        OWNER,
        model_id,
        version=now.version,
        details=replace(details, **values),
        aliases=now.aliases if aliases is None else aliases,
        collections=now.collections if collections is None else collections,
    )
    session.flush()


def test_adding_a_model_is_one_entry_with_everything_that_was_filled_in(session: Session) -> None:
    created = library.create_model(
        session,
        OWNER,
        NewModel(
            "Cable comb",
            source_url="https://example.com/comb",
            tags=("cable", "desk"),
            collections=("Garden",),
        ),
    )

    [entry] = entries_of(session, created.model_id)
    check_entry(
        entry,
        reads="Added [Cable comb]",
        under="From a link, no file yet.",
        own={created.model_id: ("You added it", "From a link, no file yet.")},
    )
    assert [item.name for item in entry.items if item.kind == "collection"] == ["Garden"]
    assert entry.undo.reason == "not_offered"


def test_a_model_made_from_a_file_names_it(session: Session) -> None:
    created = library.create_model(session, OWNER, NewModel("Comb", file_name="comb <v2>.3mf"))

    [entry] = entries_of(session, created.model_id)
    assert written_out(entry.detail) == "From **comb <v2>.3mf**. 1 part, no estimate yet."


def test_a_renamed_model_keeps_its_old_name_in_older_entries(session: Session, comb: UUID) -> None:
    save(session, comb, name='Comb <b>{old}</b> "2"')
    save(session, comb, name="Cable comb, 7 slots")

    second, first, added = entries_of(session, comb)
    check_entry(
        first,
        reads='Renamed **Cable comb** to [Comb <b>{old}</b> "2"]',
        own={comb: ('You renamed it to **Comb <b>{old}</b> "2"**', "")},
    )
    assert written_out(second.sentence).endswith("to [Cable comb, 7 slots]")
    assert written_out(added.sentence) == "Added [Cable comb]"
    # The newer name stands in the way of undoing the first rename.
    assert first.undo.availability is UndoAvailability.IMPOSSIBLE
    assert first.undo.by_event_id == second.id
    assert second.undo.availability is UndoAvailability.POSSIBLE


def test_other_words_in_the_code_leave_stored_entries_alone(
    session: Session, comb: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    library.set_archived(session, OWNER, comb, True)
    monkeypatch.setattr(
        history_text, "model_archived", lambda model, archived: Words(sentence=t"Hid {model}")
    )

    assert written_out(the_entry(session, "model.archived").sentence) == "Archived [Cable comb]"


@pytest.mark.parametrize(
    ("before", "after", "reads", "own", "under"),
    [
        (
            {},
            {"notes": "Print flat"},
            "Added a note to [Cable comb]",
            "You added a note",
            'None to "Print flat".',
        ),
        (
            {"notes": "Print flat."},
            {"notes": "Print\nupright!"},
            "Changed the note of [Cable comb]",
            "You changed the note",
            '"Print flat." to "Print upright!".',
        ),
        (
            {"description": "A comb"},
            {"description": "  "},
            "Removed the description of [Cable comb]",
            "You removed the description",
            '"A comb" to none.',
        ),
        (
            {},
            {"creator": "Prusa"},
            "Added the maker of [Cable comb]",
            "You added the maker",
            "Unknown to Prusa.",
        ),
        (
            {"aliases": ["kabel"]},
            {"aliases": ["Kabel", "kam"]},
            "Changed the other names of [Cable comb]",
            "You changed the other names",
            "kabel to Kabel, kam.",
        ),
        (
            {},
            {"licence": "MIT", "notes": "x" * 100},
            "Changed 2 details of [Cable comb]",
            "You changed 2 details",
            f'Licence unknown to MIT. Note none to "{"x" * 79}…".',
        ),
    ],
)
def test_changed_details(
    session: Session,
    comb: UUID,
    before: dict[str, Any],
    after: dict[str, Any],
    reads: str,
    own: str,
    under: str,
) -> None:
    if before:
        save(session, comb, **before)

    known = len(entries_of(session, comb))
    save(session, comb, **after)

    entries = entries_of(session, comb)
    assert len(entries) == known + 1
    check_entry(entries[0], reads=reads, under=under, own={comb: (own, under)})
    assert entries[0].undo.availability is UndoAvailability.POSSIBLE


def test_saving_a_form_without_a_change_writes_nothing(session: Session, comb: UUID) -> None:
    save(session, comb, notes="  ", description="", collections=["Garden"])
    known = len(entries_of(session, comb))

    save(session, comb, notes="", collections=["garden"])

    assert len(entries_of(session, comb)) == known


def test_saving_a_model_that_was_made_with_blank_fields_writes_nothing(session: Session) -> None:
    blank = NewModel("Comb", description="", creator=" ", origin="", licence=" ", notes="  ")
    comb = library.create_model(session, OWNER, blank).model_id

    save(session, comb)
    save(session, comb, description="", notes="  ")

    assert len(entries_of(session, comb)) == 1


def test_collections_in_the_edit_form_are_found_from_the_collection_too(
    session: Session, comb: UUID
) -> None:
    save(session, comb, collections=["Garden", "Desk"])

    added = entries_of(session, comb)[0]
    check_entry(
        added,
        reads="Added [Cable comb] to [Desk] and [Garden]",
        own={comb: ("You added it to [Desk] and [Garden]", "")},
    )

    save(session, comb, collections=["Garden", "Outdoor"])

    changed = entries_of(session, comb)[0]
    under = "Desk, Garden to Garden, Outdoor."
    check_entry(
        changed,
        reads="Changed the collections of [Cable comb]",
        under=under,
        own={comb: ("You changed the collections", under)},
    )
    desk = next(item.id for item in added.items if item.name == "Desk")
    assert [entry.id for entry in entries_of(session, desk)] == [changed.id, added.id]
    assert entries_of(session, comb)[1].undo.availability is UndoAvailability.IMPOSSIBLE


def test_favourites_and_the_archive(session: Session, comb: UUID) -> None:
    for wanted in (True, True, False):
        library.set_favourite(session, OWNER, comb, wanted)
        library.set_archived(session, OWNER, comb, wanted)

    entries = list(reversed(entries_of(session, comb)))[1:]
    assert [written_out(entry.sentence) for entry in entries] == [
        "Added [Cable comb] to favourites",
        "Archived [Cable comb]",
        "Removed [Cable comb] from favourites",
        "Put back [Cable comb]",
    ]
    assert [written_out(entry.items[0].sentence) for entry in entries] == [
        "You added it to favourites",
        "You archived it",
        "You removed it from favourites",
        "You put it back",
    ]


def test_links(session: Session, comb: UUID) -> None:
    old = "https://example.com/comb"
    new = "https://example.com/comb-2"
    link_id = library.add_source(session, OWNER, comb, old)
    library.add_source(session, OWNER, comb, old)
    library.update_source(session, OWNER, link_id, old, "Shop")
    library.update_source(session, OWNER, link_id, old, "Shop")
    library.update_source(session, OWNER, link_id, new, "Shop")
    library.remove_source(session, OWNER, link_id)
    library.remove_source(session, OWNER, link_id)

    entries = list(reversed(entries_of(session, comb)))[1:]
    assert [(written_out(entry.sentence), written_out(entry.detail)) for entry in entries] == [
        ("Added a link to [Cable comb]", old),
        ("Changed the link of [Cable comb]", "Label none to Shop."),
        ("Changed the link of [Cable comb]", f"{old} to {new}"),
        ("Removed the link of [Cable comb]", new),
    ]
    # Only the label changed there, so the address is not among the changes.
    assert set(entries[1].changes) == {"label"}


@pytest.mark.parametrize("change", ["update", "remove"])
def test_the_same_change_of_a_link_from_two_devices_is_one_entry(
    session_factory: sessionmaker[Session], change: str
) -> None:
    with unit_of_work(session_factory) as session:
        comb = library.create_model(session, OWNER, NewModel("Comb")).model_id
        link_id = library.add_source(session, OWNER, comb, "https://example.com/comb")

    def save_link(session: Session) -> None:
        if change == "update":
            library.update_source(session, OWNER, link_id, "https://example.com/new", None)
        else:
            library.remove_source(session, OWNER, link_id)

    def save_on_another_device() -> None:
        with unit_of_work(session_factory) as other:
            save_link(other)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(session_factory) as first:
            save_link(first)
            second = pool.submit(save_on_another_device)
            wait_until_blocked(session_factory)

        second.result(timeout=10)

    with session_factory() as session:
        # The model, its link and one change of the link.
        assert len(entries_of(session, comb)) == 3


def test_files(session: Session, comb: UUID) -> None:
    stored_file_id = library.store_file(session, BytesIO(b"synthetic")).id
    new = NewModelFile(comb, None, stored_file_id, "comb.stl", FileRole.MODEL)
    file_id = library.attach_file(session, OWNER, new)
    library.attach_file(session, OWNER, new)
    library.mark_file_missing(session, file_id, True)
    library.mark_file_missing(session, file_id, True)
    library.mark_file_missing(session, file_id, False)

    returned, missing, added = entries_of(session, file_id)
    check_entry(
        added,
        reads="Added **comb.stl** to [Cable comb]",
        linked={comb},
        own={comb: ("You added **comb.stl**", "")},
    )
    under = "It is no longer in its folder."
    check_entry(
        missing,
        reads="Couldn't find **comb.stl**",
        under=under,
        linked={comb},
        own={comb: ("Filamentry couldn't find **comb.stl**", under)},
    )
    assert (missing.outcome, missing.actor_type) == (ActivityOutcome.FAILED, APP.type)
    assert written_out(returned.sentence) == "Found **comb.stl** again"


def test_what_comes_with_the_demo_is_marked_and_has_the_demo_time(session: Session) -> None:
    moment = datetime(2026, 1, 13, 17, 5, tzinfo=UTC)

    with library.recorded_as_demo(moment):
        comb = library.create_model(session, OWNER, NewModel("Cable comb")).model_id
        library.add_tag(session, OWNER, comb, "cable")

    library.add_tag(session, OWNER, comb, "desk")

    own, tag, added = entries_of(session, comb)
    assert [own.sample, tag.sample, added.sample] == [False, True, True]
    assert tag.occurred_at == added.occurred_at == moment
    assert own.occurred_at > moment
    assert tag.undo.reason == "sample_entry"
    assert own.undo.availability is UndoAvailability.POSSIBLE


def test_an_accepted_description_leaves_the_entry_to_the_ai_module(
    session: Session, comb: UUID
) -> None:
    library.set_description(session, OWNER, comb, "Holds cables", based_on=None)

    assert model_detail(session, comb).description == "Holds cables"
    assert len(entries_of(session, comb)) == 1


def test_every_field_of_the_form_can_be_changed_at_once(session: Session, comb: UUID) -> None:
    fields = ("name", "description", "creator", "origin", "licence", "attribution", "notes")
    save(session, comb, aliases=["kam"], collections=["Desk"], **dict.fromkeys(fields, "New"))

    entry = entries_of(session, comb)[0]
    assert written_out(entry.sentence) == "Changed 9 details of [New]"
    assert set(entry.changes) == {*fields, "aliases", "collections"}
