"""The sample data gives the numbers of docs/design/D1.md, and loading it twice changes nothing."""

import csv
import io
import json
from collections import Counter
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.ai import suggestions
from filamentry.ai.schemas_tags import SuggestionView
from filamentry.core.database import Base
from filamentry.core.jobs import Job, JobRegistry, JobStatus, Lane, run_next_job
from filamentry.core.settings import get_settings
from filamentry.demo import seed
from filamentry.demo.__main__ import main
from filamentry.demo.data import DemoFile
from filamentry.demo.files import open_file
from filamentry.demo.library_data import ENCLOSURE_PLATES, MODELS
from filamentry.demo.seed import Loaded, load_demo
from filamentry.demo.spool_data import SPOOLS, spool_id_of
from filamentry.demo.state import read_progress
from filamentry.imports import jobs
from filamentry.imports import service as imports
from filamentry.library import service as library
from filamentry.library.contracts import (
    Choice,
    LibraryQuery,
    NewModel,
    PrintedWithin,
    TagAddedBy,
)
from filamentry.library.schemas_browse import PreviewState
from filamentry.printer import service as printer
from filamentry.printer.models import Printer
from filamentry.spools import service as spools
from filamentry.spools.administration import NewSpool, SpoolDescription
from filamentry.spools.contracts import SlotChange, SlotContent, SlotKind

# The day of the recording.
DEMO_DAY = date(2026, 1, 15)


@pytest.fixture
def demo(session: Session) -> Session:
    load_demo(session)

    return session


def counted(choices: tuple[Choice, ...]) -> dict[str, int]:
    return {choice.label: choice.count for choice in choices}


@pytest.mark.postgres
def test_every_number_behind_a_filter_is_the_one_of_the_design(demo: Session) -> None:
    choices = library.filter_choices(demo, LibraryQuery(today=DEMO_DAY, demo_today=DEMO_DAY))

    assert choices.total == 13
    assert counted(choices.materials) == {"PETG": 7, "PLA": 5, "unknown": 1}
    assert counted(choices.colours) == {
        "White": 6,
        "Black": 5,
        "Sage": 2,
        "Blue": 1,
        "Orange": 1,
        "Red": 1,
        "unknown": 1,
    }
    assert counted(choices.collections) == {
        "Apartment": 3,
        "Incoming": 1,
        "Parser tests": 1,
        "Storage": 4,
        "Workshop": 4,
        "none": 0,
    }
    assert counted(choices.tags) == {
        "PETG": 2,
        "tools": 2,
        **dict.fromkeys(["25 mm", "92 mm", "cable", "desk", "fit test", "plants", "sleeve"], 1),
        "two halves": 1,
        "two plates": 1,
    }
    assert list(counted(choices.tags))[:2] == ["PETG", "tools"]
    assert counted(choices.sizes) == {"s": 3, "m": 3, "l": 3, "unknown": 4}
    assert counted(choices.part_counts) == {"one": 12, "several": 1}
    assert counted(choices.creators) == {"You": 7, "Noordwerk": 3, "unknown": 3}
    assert counted(choices.source_kinds) == {
        "own_design": 7,
        "web_link": 4,
        "file_only": 2,
        "unknown": 0,
    }
    assert counted(choices.licence_groups) == {
        "own_work": 7,
        "credit_maker": 2,
        "not_for_sale": 1,
        "unknown": 3,
    }
    assert counted(choices.fits) == {"fits": 1, "poor_or_failed": 1, "not_checked": 11}
    assert counted(choices.printers) == {"Centauri Carbon 2": 7, "never": 6}
    assert counted(choices.printed_within) == {"7": 1, "30": 3, "older": 4, "never": 6}
    assert counted(choices.last_results) == {
        "good": 6,
        "partly_good": 0,
        "failed": 1,
        "cancelled": 0,
        "unknown": 0,
        "never": 6,
    }


@pytest.mark.postgres
def test_the_contents_list_has_the_numbers_of_the_design(demo: Session) -> None:
    counts = library.library_counts(demo)
    overview = library.list_tags(demo)
    added_by = {tag.name: tag.added_by for tag in overview.tags}
    names, _ = library.list_other_names(demo, limit=24, offset=0)
    [search] = library.list_saved_searches(demo)

    assert (counts.all_models, counts.favourites, counts.recently_opened) == (13, 3, 6)
    assert (counts.archived, counts.tags, overview.suggestions_waiting) == (3, 11, 5)
    assert added_by.pop("PETG") is TagAddedBy.YOU_AND_AI
    assert added_by.pop("cable") is TagAddedBy.AI_AUTOMATIC
    assert added_by.pop("plants") is TagAddedBy.AI_ACCEPTED
    assert set(added_by.values()) == {TagAddedBy.YOU}
    assert len(names) == 5
    assert (search.name, search.filters.max_grams) == (
        "Black PETG under 50 g",
        Decimal(50),
    )


@pytest.mark.postgres
def test_a_filter_narrows_the_choices_of_the_others_but_not_its_own(demo: Session) -> None:
    with_white = library.filter_choices(demo, LibraryQuery(colours=("White",)))

    assert counted(with_white.materials) == {"PETG": 6, "PLA": 0, "unknown": 0}
    assert counted(with_white.colours)["Black"] == 5


@pytest.mark.postgres
def test_the_day_of_the_recording_counts_for_its_prints(demo: Session) -> None:
    recent = LibraryQuery(printed_within=PrintedWithin.DAYS_7)

    assert library.ranked_models(demo, recent).model_ids == ()

    on_that_day = LibraryQuery(printed_within=PrintedWithin.DAYS_7, demo_today=DEMO_DAY)
    [sleeve] = library.model_summaries(demo, library.ranked_models(demo, on_that_day).model_ids)

    assert sleeve.name == "Split Ethernet sleeve"


def everything(session: Session) -> dict[str, int]:
    session.flush()

    return {
        table.name: session.scalar(select(func.count()).select_from(table)) or 0
        for table in Base.metadata.sorted_tables
    }


@pytest.mark.postgres
def test_the_sleeve_warns_of_its_first_revision(demo: Session) -> None:
    model_ids = library.ranked_models(demo, LibraryQuery(today=DEMO_DAY)).model_ids
    avoided = {
        model.name: [(one.revision_label, one.note) for one in model.avoid]
        for model in library.model_summaries(demo, model_ids)
        if model.avoid
    }

    assert avoided["Split Ethernet sleeve"] == [("a", "Lip did not sit flat")]


@pytest.mark.postgres
def test_loading_twice_changes_nothing(session: Session) -> None:
    first = load_demo(session)
    before = everything(session)
    stock = spools.list_stock(session)

    second = load_demo(session)

    assert (first, second) == (Loaded.LOADED, Loaded.ALREADY_THERE)
    assert everything(session) == before
    assert spools.list_stock(session) == stock


@pytest.mark.postgres
def test_the_command_says_what_it_did(
    session_factory: sessionmaker[Session], capsys: pytest.CaptureFixture[str]
) -> None:
    assert (main(), main()) == (0, 0)
    assert capsys.readouterr().out.count("loaded") == 2

    with session_factory.begin() as session:
        assert library.library_counts(session).all_models == 13
        library.create_model(session, OWNER, NewModel("Corner clip"))

    # Beside the owner's own model it was loaded already.
    assert main() == 0


@pytest.mark.postgres
def test_the_spools_have_their_codes_and_old_prints_took_nothing_off(demo: Session) -> None:
    stock = {one.code: (one.label, one.net_g) for one in spools.list_stock(demo)}

    assert stock == {
        "B-04": ("Black A", Decimal(192)),
        "B-05": ("Black B", Decimal(158)),
        "B-06": ("Black C", Decimal(176)),
        "B-07": ("Black D", Decimal(164)),
        "W-02": ("White", Decimal(584)),
        "O-01": ("Orange 1", Decimal(612)),
        "S-01": ("Sage 1", None),
    }
    assert all(one.simulated for one in spools.list_stock(demo))

    own_id = spools.add_spool(
        demo, OWNER, NewSpool(SpoolDescription("Black E", "PETG", colour_name="Black"))
    )
    [own] = spools.list_stock(demo, [own_id])

    assert (own.code, own.simulated) == ("B-08", False)


def recorded_slots(session: Session) -> tuple[UUID, dict[int | None, str | None]]:
    """Per slot the code of its spool, None for empty; the spool holder under None."""
    printer_id = printer.source_state(session).printer_id
    assert printer_id is not None
    codes = {one.spool_id: one.code for one in spools.list_stock(session)}
    places = spools.slot_states(session, printer_id)
    known = {
        place.channel: codes[place.spool_id] if place.spool_id else None
        for place in (*places.slots, places.holder)
        if place.content is not SlotContent.UNKNOWN
    }

    return printer_id, known


@pytest.fixture
def recording(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FILAMENTRY_REPLAY_URL", "http://replay.internal.test:8793")
    get_settings.cache_clear()


@pytest.mark.postgres
def test_the_command_alone_fills_the_slots_of_the_recorded_printer(
    session_factory: sessionmaker[Session], recording: None
) -> None:
    assert main() == 0

    with session_factory() as session:
        _, slots = recorded_slots(session)

    # Slot 4 is left out: nobody says what is in it. None without a number is the spool holder.
    assert slots == {1: "B-04", 2: "W-02", 3: None, None: None}


@pytest.mark.postgres
def test_a_demo_from_before_the_recording_gets_its_slots_once(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    load_demo(session)
    monkeypatch.setenv("FILAMENTRY_REPLAY_URL", "http://replay.internal.test:8793")
    get_settings.cache_clear()

    load_demo(session)
    _, slots = recorded_slots(session)
    before = everything(session)
    load_demo(session)

    assert slots == {1: "B-04", 2: "W-02", 3: None, None: None}
    assert everything(session) == before


@pytest.mark.postgres
def test_loading_again_leaves_a_spool_where_the_owner_put_it(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    load_demo(session)
    other = Printer(
        key="other",
        provider="replay",
        display_name="Other printer",
        simulated=True,
        verified_hardware=False,
        capabilities={},
    )
    session.add(other)
    session.flush()
    [spool] = [one for one in spools.list_stock(session) if one.code == "B-04"]
    change = SlotChange(other.id, SlotKind.FEEDER, 1, spool.spool_id, None)
    spools.assign_slot(session, OWNER, change)

    monkeypatch.setenv("FILAMENTRY_REPLAY_URL", "http://replay.internal.test:8793")
    get_settings.cache_clear()
    load_demo(session)

    _, slots = recorded_slots(session)
    [there, *_] = spools.slot_states(session, other.id).slots
    assert there.spool_id == spool.spool_id
    # Slot 1 of the recorded printer stays unknown.
    assert slots == {2: "W-02", 3: None, None: None}


@pytest.mark.postgres
def test_the_slot_entries_of_the_demo_are_samples_that_cannot_be_undone(
    session: Session, recording: None
) -> None:
    load_demo(session)

    slots, total = activity.list_events(
        session, ActivityFilter(actions=("slot.assigned",)), limit=10
    )

    loaded_since = datetime(2026, 1, 15, 7, tzinfo=UTC)
    assert total == 4
    assert all(entry.sample and entry.occurred_at == loaded_since for entry in slots)
    assert {entry.undo.reason for entry in slots} <= {"sample_entry", "not_offered"}


@pytest.mark.postgres
def test_loading_again_keeps_what_the_owner_put_in_a_slot(
    session: Session, recording: None
) -> None:
    load_demo(session)
    printer_id, _ = recorded_slots(session)
    black_b = spools.find_by_code(session, "B-05")
    assert black_b is not None
    change = SlotChange(printer_id, SlotKind.FEEDER, 1, black_b.spool_id)
    spools.assign_slot(session, OWNER, change)

    for model_id in library.ranked_models(session, LibraryQuery(include_archived=True)).model_ids:
        library.set_archived(session, OWNER, model_id, True)
        library.delete_model(session, OWNER, model_id)

    load_demo(session)

    assert recorded_slots(session)[1][1] == "B-05"


@pytest.mark.postgres
def test_it_loads_beside_own_models_with_the_same_name(session: Session) -> None:
    """D9, "Yours is never touched": both exist."""
    own = library.create_model(session, OWNER, NewModel("Headphone hook", notes="Mine"))

    assert load_demo(session) is Loaded.LOADED

    everything = library.ranked_models(session, LibraryQuery()).model_ids
    models = library.model_summaries(session, everything)
    assert library.library_counts(session).all_models == 14
    assert [one.name for one in models if not one.is_demo] == ["Headphone hook"]
    assert library.model_context(session, own.model_id).notes == "Mine"


@pytest.mark.postgres
def test_the_demo_comes_back_beside_the_sample_spools_that_stayed(demo: Session) -> None:
    stock = spools.list_stock(demo)
    # Nothing is reserved on it, so it can be used up.
    [orange] = [one for one in stock if one.label == "Orange 1"]
    spools.retire_spool(demo, OWNER, orange.spool_id)

    for model_id in library.ranked_models(demo, LibraryQuery(include_archived=True)).model_ids:
        library.set_archived(demo, OWNER, model_id, True)
        library.delete_model(demo, OWNER, model_id)

    assert load_demo(demo) is Loaded.LOADED
    assert library.library_counts(demo).all_models == 13
    # Their stock numbers move, because the sample plan reserved on them again.
    assert [(one.spool_id, one.net_g) for one in spools.list_stock(demo)] == [
        (one.spool_id, one.net_g) for one in stock if one is not orange
    ]


@pytest.mark.postgres
def test_a_sample_spool_gets_the_next_free_code_and_name(session: Session, recording: None) -> None:
    """C41 and D4: the spool of the owner keeps both."""
    own_id = spools.add_spool(session, OWNER, NewSpool(SpoolDescription("first", "PETG", "White")))
    spools.add_spool(session, OWNER, NewSpool(SpoolDescription("white", "PETG", "White")))
    [second] = [one for one in spools.list_stock(session) if one.spool_id != own_id]
    assert (second.code, second.label) == ("W-02", "white")

    load_demo(session)

    [sample] = spools.list_stock(session, [spool_id_of(SPOOLS[4])])
    assert (sample.code, sample.label) == ("W-03", "White 2")
    assert spools.list_stock(session, [second.spool_id]) == [second]
    assert recorded_slots(session)[1][2] == "W-03"
    assert read_progress(session).differences == (
        "The sample spool White is called White 2, because you have a spool with that name"
        " and has the code W-03, because W-02 is in use.",
    )


@pytest.mark.postgres
def test_a_sample_plan_that_is_not_accepted_is_told(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C41: beside an accepted plan of the owner."""
    monkeypatch.setattr(seed, "load_plan", lambda session: False)
    load_demo(session)

    assert read_progress(session).differences == (
        "The demo plan isn’t accepted and reserves nothing. It is in the planner’s history.",
    )


@pytest.mark.postgres
def test_every_entry_is_a_sample_from_the_time_of_the_recording(demo: Session) -> None:
    entries, _ = activity.list_events(demo, ActivityFilter(), limit=500)

    assert entries
    assert all(entry.sample for entry in entries)
    assert max(entry.occurred_at for entry in entries) < datetime(2026, 1, 15, 18, tzinfo=UTC)
    assert {entry.undo.reason for entry in entries} <= {"sample_entry", "not_offered"}


@pytest.mark.postgres
def test_the_enclosure_has_its_parts_and_plates(demo: Session, handover_fixtures: Path) -> None:
    [found] = library.ranked_models(demo, LibraryQuery(text="enclosure")).model_ids[:1]
    [enclosure] = library.model_summaries(demo, [found])
    plates = imports.plates_for_model(demo, found)
    rows = list(csv.DictReader(io.StringIO((handover_fixtures / "plates.csv").read_text())))

    assert (enclosure.standing.needed_parts, enclosure.is_simple) == (7, False)
    assert sum(part.quantity for part in enclosure.standing.in_use) == 14
    assert [one.colour_name for one in enclosure.filaments] == ["White", "Black"]
    assert len(plates) == 12
    assert [
        (one.number, one.name, one.channels[0][1], one.channels[0][2], str(one.duration_s))
        for one in ENCLOSURE_PLATES
    ] == [
        (row["plate"], row["name"], row["colour"], row["estimate_g"], row["duration_s"])
        for row in rows
    ]


@pytest.mark.postgres
def test_the_suggested_tags_wait_under_suggested_tags_and_are_no_older_data(demo: Session) -> None:
    page = suggestions.page(demo, SuggestionView.AI, limit=100, offset=0)
    waiting = {
        (model.model_name, one.tag, one.changed_since)
        for model in page.items
        for one in model.suggestions
    }

    assert waiting == {(model.name, tag, None) for model in MODELS for tag in model.suggested}


def test_the_packaged_data_is_that_of_the_handover(handover_fixtures: Path) -> None:
    by_key = {model.key: model for model in MODELS}

    for entry in json.loads((handover_fixtures / "catalogue.json").read_text()):
        model = by_key[entry["id"]]
        own_tags = {*model.tags, *model.accepted_from_ai}

        assert (model.name, model.collection) == (entry["name"], entry["collection"])
        assert (own_tags, set(model.aliases)) == (set(entry["tags"]), set(entry["aliases"]))
        assert list(model.suggested) == entry["ai_proposals"]

    for row in csv.DictReader(io.StringIO((handover_fixtures / "spools.csv").read_text())):
        [spool] = [one for one in SPOOLS if one.label == row["spool"]]

        assert (str(spool.gross_g), str(spool.tare_g)) == (row["gross_g"], row["tare_g"])


def test_the_packaged_files_are_those_of_the_handover(handover_fixtures: Path) -> None:
    packaged = {
        file.packaged for model in MODELS for one in model.revisions for file in one.files
    } - {None}
    originals = {path.name: path for path in handover_fixtures.glob("*/*") if path.is_file()}

    assert len(packaged) == 5

    for name in packaged:
        assert name is not None

        with open_file(DemoFile(name, packaged=name), ()) as stream:
            assert stream.read() == originals[name].read_bytes()


def test_the_sizes_cover_every_choice() -> None:
    sizes = Counter(
        file.size is not None for model in MODELS for one in model.revisions for file in one.files
    )

    # Only the plant pot feet have a file that doesn't say its unit.
    assert sizes[False] == 1


@pytest.mark.postgres
def test_the_worker_draws_the_files_that_the_command_loaded(
    session_factory: sessionmaker[Session],
) -> None:
    main()

    with session_factory() as session:
        assert preview_states(session) == {
            PreviewState.MAKING,
            PreviewState.NO_FILE,
            PreviewState.LINK_ONLY,
        }

    run_parsing_lane(session_factory)

    with session_factory() as session:
        assert preview_states(session) == {
            PreviewState.READY,
            PreviewState.NO_FILE,
            PreviewState.LINK_ONLY,
        }


@pytest.mark.postgres
def test_loading_again_draws_only_what_has_no_picture(
    session_factory: sessionmaker[Session],
) -> None:
    main()
    # As in a demo that was loaded before its files got pictures.
    with session_factory.begin() as session:
        session.execute(delete(Job))

    main()
    run_parsing_lane(session_factory)
    main()

    with session_factory() as session:
        assert PreviewState.MAKING not in preview_states(session)
        assert session.scalar(select(func.count()).where(Job.status == JobStatus.QUEUED)) == 0


def preview_states(session: Session) -> set[PreviewState]:
    everything = LibraryQuery(include_archived=True)
    model_ids = library.ranked_models(session, everything).model_ids

    return {one.preview_state for one in library.model_summaries(session, model_ids)}


def run_parsing_lane(session_factory: sessionmaker[Session]) -> None:
    registry = JobRegistry()
    jobs.register(registry)

    while run_next_job(session_factory, registry, Lane.PARSING):
        pass
