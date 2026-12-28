"""Removing the demo data takes the samples away and nothing of the owner (D9, "Removing", C15)."""

import io
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from time import monotonic, sleep
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.ai import trial_state
from filamentry.core.clock import utc_now
from filamentry.core.database import Base
from filamentry.core.errors import ConflictError
from filamentry.core.jobs import Job, JobRegistry, JobStatus, Lane, run_next_job
from filamentry.core.settings import get_settings
from filamentry.core.signals import Provenance
from filamentry.demo import removal
from filamentry.demo.data import at
from filamentry.demo.loading import load
from filamentry.demo.seed import NOTHING_MADE, load_demo
from filamentry.demo.spool_data import SPOOLS, spool_id_of
from filamentry.demo.state import mark_loaded
from filamentry.imports import gate
from filamentry.imports.parsing import reader
from filamentry.imports.parsing.types import ImportKind, ParsedFile, ParseLimits
from filamentry.imports.pipeline import PICTURES_JOB, pictures_job
from filamentry.library import demo_removal
from filamentry.library import service as library
from filamentry.library.contracts import (
    FileRole,
    LibraryQuery,
    NewModel,
    NewModelFile,
    NewRevision,
)
from filamentry.library.memberships import join_collection
from filamentry.library.models import (
    Collection,
    Model,
    ModelFile,
    SavedSearch,
    StoredFile,
    TagName,
)
from filamentry.library.saved_filters import SavedFilters
from filamentry.planner import plan_store
from filamentry.planner import service as planner
from filamentry.planner.accepting import plan_rows
from filamentry.planner.models import ProjectRow, RunRow
from filamentry.planner.plan_contracts import PlanState
from filamentry.planner.plan_models import PlanRow, PlanRunRow, ReminderRow
from filamentry.printer import attempts, registry
from filamentry.printer import service as printer
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import AttemptState, OwnerResult
from filamentry.printer.models import Attempt, AttemptContentRow, Printer
from filamentry.printer.observer import Observation
from filamentry.printer.saved_form import Confirmation
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading, NewSpool, SpoolDescription
from filamentry.spools.contracts import UsageLine
from filamentry.spools.models import ReservationRow, Spool
from tests.filament_scene import follow
from tests.planner_scene import accepted_plan
from tests.test_printer_results_support import Workshop, workshop

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]

type Rows = dict[str, dict[tuple[Any, ...], dict[str, Any]]]

# Told apart by the test itself: the history only grows, and these are of the app and not of the
# owner. The last number given out as a code never goes back, so that no code is used twice.
_NOT_COMPARED = {
    "activity_events",
    "core_idempotency",
    "core_jobs",
    "demo_state",
    "jobs",
    "spools_code_counters",
}
# "How often the demo data was removed", for the undo of sample hours.
_COUNTED_BY_THE_APP = {"planner_settings": {"sample_removals"}}


def every_row(session: Session) -> Rows:
    session.flush()
    session.expire_all()
    found: Rows = {}

    for table in Base.metadata.sorted_tables:
        if table.name in _NOT_COMPARED or "idempotency" in table.name:
            continue

        left_out = _COUNTED_BY_THE_APP.get(table.name, set())
        found[table.name] = {
            tuple(getattr(row, column.name) for column in table.primary_key): {
                name: value for name, value in row._mapping.items() if name not in left_out
            }
            for row in session.execute(select(table))
        }

    return found


def remove_while(
    factory: sessionmaker[Session], seen: str, owner_saves: Callable[[Session], object]
) -> None:
    """The owner's save has its locks first, and is stored once the removal waits for it."""

    def removes() -> None:
        with factory.begin() as session:
            removal.remove(session, seen)

    with ThreadPoolExecutor(max_workers=1) as pool, factory() as owner:
        owner_saves(owner)
        owner.flush()
        removing = pool.submit(removes)
        wait_until_blocked(factory, removing)
        owner.commit()
        removing.result(timeout=60)


def wait_until_blocked(factory: sessionmaker[Session], running: Future[None]) -> None:
    waiting = text(
        "SELECT count(*) FROM pg_stat_activity"
        " WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )
    until = monotonic() + 30

    while not running.done() and monotonic() < until:
        with factory() as session:
            if session.scalar(waiting):
                return

        sleep(0.05)


def remove(factory: sessionmaker[Session]) -> None:
    with factory.begin() as session:
        removal.remove(session, removal.preview(session).seen)


def add_file(session: Session, model_id: UUID, name: str, data: bytes) -> UUID:
    stored = library.store_file(session, io.BytesIO(data))

    return library.attach_file(
        session,
        OWNER,
        NewModelFile(
            model_id=model_id,
            revision_id=None,
            stored_file_id=stored.id,
            display_name=name,
            role=FileRole.MODEL,
        ),
    )


def sample(session: Session, name: str) -> UUID:
    return session.scalars(select(Model.id).where(Model.is_demo, Model.name == name)).one()


@pytest.fixture
def own_things(workshop: Workshop) -> Workshop:
    """An own printer with prints, spools, reservations and slots, and an own model that shares its
    collection and tags with the samples."""
    model_id = workshop.model("Corner clip")
    plate = workshop.plate("Corner clip", "01", "6")
    printed = workshop.observed("Corner clip", started="18:00", ended="19:00", plate_id=plate)
    workshop.confirm(printed, lines=[workshop.line("Black A", "6")])
    workshop.observed("Not confirmed", 2, started="19:30", ended="20:00")

    with workshop.factory.begin() as session:
        library.add_tag(session, OWNER, model_id, "tools")
        library.create_model(
            session, OWNER, NewModel("Cable comb, 7 slots", collections=("Storage",), notes="Mine")
        )
        library.create_saved_search(session, OWNER, "Mine", SavedFilters(materials=("PETG",)))

    return workshop


def test_every_row_of_the_owner_is_as_it_was(own_things: Workshop) -> None:
    factory = own_things.factory

    with factory() as session:
        before = every_row(session)

    load(factory)

    with factory() as session:
        loaded = every_row(session)

    # Loading touched nothing either.
    for name, rows in before.items():
        for key, row in rows.items():
            if name != "planner_settings":
                assert loaded[name][key] == row, name

    remove(factory)

    with factory() as session:
        after = every_row(session)

    settings = after.pop("planner_settings")
    before.pop("planner_settings")
    assert after == before
    assert [(row["weekday_hours"], row["hour_sources"]) for row in settings.values()] == [
        (None, {})
    ]


def test_the_example_of_a_camera_trial_comes_and_goes_with_the_demo(own_things: Workshop) -> None:
    load(own_things.factory)

    with own_things.factory() as session:
        example = trial_state.with_result(session)
        assert example is not None and example.is_example

    remove(own_things.factory)

    with own_things.factory() as session:
        assert trial_state.with_result(session) is None


def test_removing_examples_ends_their_queued_picture_jobs(own_things: Workshop) -> None:
    factory = own_things.factory
    load(factory)

    with factory() as session:
        jobs = session.scalars(select(Job).where(Job.kind == PICTURES_JOB)).all()
        job_ids = [one.id for one in jobs]
        assert job_ids

    remove(factory)
    registry = JobRegistry()
    registry.handler(PICTURES_JOB, pictures_job, Lane.PARSING)

    while run_next_job(factory, registry, Lane.PARSING):
        pass

    with factory() as session:
        jobs = session.scalars(select(Job).where(Job.id.in_(job_ids))).all()
        assert len(jobs) == len(job_ids)
        assert all(one.status == JobStatus.CANCELLED for one in jobs)


@pytest.mark.parametrize("photo", [False, True])
def test_removing_examples_during_rendering_leaves_no_preview_files(
    own_things: Workshop, monkeypatch: pytest.MonkeyPatch, photo: bool
) -> None:
    factory = own_things.factory
    load(factory)
    rendered: list[Path] = []

    def finish_render(output_dir: Path) -> str:
        name = reader.THUMBNAIL_NAME
        (output_dir / name).write_bytes(b"synthetic thumbnail")
        rendered.append(output_dir)
        remove(factory)
        return name

    def model(
        path: Path, name: str, output_dir: Path, limits: ParseLimits, **options: Any
    ) -> ParsedFile:
        return ParsedFile(kind=ImportKind.PLAIN_MESH, thumbnail_file=finish_render(output_dir))

    def picture(path: Path, output_dir: Path, limits: ParseLimits, **options: Any) -> str:
        return finish_render(output_dir)

    monkeypatch.setattr(gate, "is_picture", lambda header: photo)
    monkeypatch.setattr(reader, "read_file", model)
    monkeypatch.setattr(reader, "draw_photo", picture)
    registry = JobRegistry()
    registry.handler(PICTURES_JOB, pictures_job, Lane.PARSING)

    assert run_next_job(factory, registry, Lane.PARSING)
    assert rendered
    assert not list(get_settings().derived_dir.rglob(reader.THUMBNAIL_NAME))

    with factory() as session:
        status = session.scalar(
            select(Job.status).where(Job.kind == PICTURES_JOB, Job.attempts == 1)
        )
        assert status == JobStatus.CANCELLED


def test_removing_twice_and_loading_again(own_things: Workshop) -> None:
    factory = own_things.factory
    load(factory)

    with factory() as session:
        entries = activity.list_events(session, ActivityFilter(), limit=1)[1]

    remove(factory)

    with factory() as session:
        gone = every_row(session)

        with pytest.raises(ConflictError) as refusal:
            removal.preview(session)

    assert refusal.value.code == "demo_not_loaded"

    load(factory)

    # Only that it was removed and loaded again is new (C40).
    with factory() as session:
        assert activity.list_events(session, ActivityFilter(), limit=1)[1] == entries + 2

    remove(factory)

    with factory() as session:
        after = every_row(session)

    # The record of the hours counts its changes; the hours themselves are "Not set" again.
    for rows in (gone, after):
        for row in rows["planner_settings"].values():
            del row["version"], row["updated_at"]

    assert after == gone


def test_what_the_owner_shares_with_the_samples_stays(own_things: Workshop) -> None:
    factory = own_things.factory
    load(factory)

    with factory.begin() as session:
        clip = own_things.models["Corner clip"]
        # A tag and a collection that only came with the samples, now used by the owner too.
        library.add_tag(session, OWNER, clip, "92 mm")
        join_collection(session, clip, "Workshop")
        # The same bytes as a file of a sample.
        [sleeve] = session.scalars(
            select(ModelFile.stored_file_id).where(ModelFile.display_name == "sleeve-b.stl")
        )
        library.attach_file(
            session,
            OWNER,
            NewModelFile(
                model_id=clip,
                revision_id=None,
                stored_file_id=sleeve,
                display_name="my-sleeve.stl",
                role=FileRole.MODEL,
            ),
        )

    remove(factory)

    with factory() as session:
        own = library.model_context(session, own_things.models["Corner clip"])
        names = {tag.name for tag in library.list_tags(session).tags}

        assert "92 mm" in names
        assert "desk" not in names
        assert own.collections == ("Workshop",)
        assert session.scalar(select(func.count()).where(StoredFile.id == sleeve)) == 1


def test_what_goes_along_is_shown_first_and_nothing_goes_unseen(own_things: Workshop) -> None:
    factory = own_things.factory
    load(factory)

    with factory.begin() as session:
        nothing_added = removal.preview(session)
        assert nothing_added.added == ()
        assert (nothing_added.models, nothing_added.archived_models) == (13, 3)
        assert (nothing_added.spools, nothing_added.own_spools) == (7, 3)
        assert (nothing_added.own_models, nothing_added.own_prints) == (2, 2)

        comb = sample(session, "Fan guard")
        add_file(session, comb, "mine.stl", b"solid mine\nendsolid mine\n")
        library.add_tag(session, OWNER, comb, "attic")
        spools.record_reading(
            session,
            OWNER,
            spool_id_of(SPOOLS[4]),
            NewReading(gross_g=Decimal(700), measured_at=utc_now()),
        )

    with factory.begin() as session, pytest.raises(ConflictError) as refusal:
        removal.remove(session, nothing_added.seen)

    assert refusal.value.code == "demo_changed"

    with factory() as session:
        shown = removal.preview(session)

    assert [(one.kind, one.name, one.files, one.tags, one.weighings) for one in shown.added] == [
        ("model", "Fan guard", 1, 1, 0),
        ("spool", f"White 2 {_code_of_white(factory)}", 0, 0, 1),
    ]

    remove(factory)

    with factory() as session:
        assert session.scalar(select(func.count()).where(Model.is_demo)) == 0


def _code_of_white(factory: sessionmaker[Session]) -> str:
    with factory() as session:
        code = spools.list_stock(session, [spool_id_of(SPOOLS[4])])[0].code
        assert code is not None

        return code


def test_an_own_print_of_a_sample_model_stays_with_its_grams_and_name(
    own_things: Workshop,
) -> None:
    """With an own printer it is the owner's own print, on an own spool (D0, "What is demo")."""
    factory = own_things.factory
    load(factory)

    with factory() as session:
        comb = sample(session, "Hex bit tray")
        [part] = library.model_context(session, comb).parts
        own_things.models["Tray"] = comb
        own_things.revisions["Tray"] = part.revisions[0].ref.revision_id

    logged = own_things.log(
        revision_id=str(own_things.revisions["Tray"]),
        started_at="20:10",
        ended_at="21:00",
        contents=[{"revision_id": str(own_things.revisions["Tray"]), "good": 1, "failed": 0}],
        lines=[own_things.line("Black A", "7")],
    )
    assert not logged["is_demo"]
    net = own_things.net("Black A")

    remove(factory)

    assert own_things.net("Black A") == net
    assert own_things.get(logged["id"])["owner_result"] == "good"

    with factory() as session:
        [content] = session.scalars(
            select(AttemptContentRow).where(AttemptContentRow.attempt_id == UUID(logged["id"]))
        )
        assert content.model_name == "Hex bit tray"


def test_a_removal_that_fails_halfway_leaves_everything(
    own_things: Workshop, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = own_things.factory
    load(factory)

    with factory() as session:
        before = every_row(session)

    def fails(*_: object, **__: object) -> None:
        raise RuntimeError("The server stopped")

    monkeypatch.setattr(demo_removal, "remove_demo", fails)

    with pytest.raises(RuntimeError):
        remove(factory)

    with factory() as session:
        assert every_row(session) == before


# --- Beside the recorded demo ---------------------------------------------------------------------


@pytest.fixture
def recorded(
    client: TestClient, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> Iterator[Workshop]:
    """The demo data with its recorded printer, an own spool and an own model."""
    monkeypatch.setenv("FILAMENTRY_REPLAY_URL", "http://replay.internal.test:8793")
    get_settings.cache_clear()

    with session_factory.begin() as session:
        own_black = spools.add_spool(
            session,
            OWNER,
            NewSpool(
                SpoolDescription("Own black", "PETG", colour_name="Black"),
                NewReading(gross_g=Decimal(700), tare_g=Decimal(200), measured_at=utc_now()),
            ),
        )
        library.create_model(session, OWNER, NewModel("Corner clip"))

    load(session_factory)

    with session_factory() as session:
        printer_id = printer.source_state(session).printer_id
        assert printer_id is not None
        names = {one.label: one.spool_id for one in spools.list_stock(session)}

    yield Workshop(
        client, session_factory, printer_id, {**names, "Own black": own_black}, {}, is_demo=True
    )
    get_settings.cache_clear()


def test_demo_prints_go_and_the_ledger_of_an_own_spool_stays(recorded: Workshop) -> None:
    label = recorded.observed(
        "Two-tone label", 1, 2, started="18:01", ended="18:36", state=AttemptState.FAILED
    )
    recorded.confirm(
        label,
        "failed",
        lines=[recorded.line("Black A", "9"), recorded.line("White", "3", channel=2)],
    )
    recorded.observed("Test clip", started="19:00")
    assert recorded.net("Own black") == 500

    remove(recorded.factory)

    assert recorded.net("Own black") == 500

    with recorded.factory() as session:
        assert session.scalar(select(func.count(Attempt.id))) == 0
        assert session.scalar(select(func.count(Printer.id))) == 0
        assert [one.label for one in spools.list_stock(session)] == ["Own black"]


def test_the_recorded_printer_is_off_afterwards_and_comes_back_with_the_demo(
    recorded: Workshop,
) -> None:
    api = recorded.client
    assert api.get("/api/v1/printer/demo-state").json()["printer_source"] == "demo"

    seen = api.get("/api/v1/demo/removal").json()["seen"]
    key = {"Idempotency-Key": str(uuid4())}
    first = api.post("/api/v1/demo/removal", json={"seen": seen}, headers=key)
    again = api.post("/api/v1/demo/removal", json={"seen": seen}, headers=key)

    assert (first.status_code, first.json()["state"]) == (200, "none")
    assert again.json() == first.json()
    assert api.get("/api/v1/printer/demo-state").json() == {
        "demo_data_loaded": False,
        "printer_source": "off",
        "show_demo_marks": True,
    }

    # The worker goes on, and must not bring the demo printer back.
    assert registry.configured_printers(get_settings(), get_printer_settings())
    worker = Observation()
    worker.run(recorded.factory)
    worker.close()

    with recorded.factory() as session:
        assert session.scalar(select(func.count(Printer.id))) == 0

    load(recorded.factory)
    assert api.get("/api/v1/printer/demo-state").json()["printer_source"] == "demo"


def test_an_own_print_on_the_demo_printer_keeps_it(recorded: Workshop) -> None:
    with recorded.factory.begin() as session:
        own = Attempt(
            printer_id=recorded.printer_id,
            origin="manual",
            state="succeeded",
            label="Logged by name",
            simulated=False,
            started_at=utc_now() - timedelta(hours=2),
            ended_by=utc_now(),
        )
        session.add(own)

    remove(recorded.factory)

    with recorded.factory() as session:
        kept = session.get_one(Attempt, own.id)
        assert kept.printer_id == recorded.printer_id
        assert not session.get_one(Printer, recorded.printer_id).configured

    assert recorded.get(own.id)["label"] == "Logged by name"


def test_an_own_plan_list_with_a_sample_model_is_stopped_and_the_samples_go(
    own_things: Workshop,
) -> None:
    load(own_things.factory)

    with own_things.factory.begin() as session:
        session.add(ProjectRow(model_id=sample(session, "Headphone hook"), sets=1))
        session.add(ProjectRow(model_id=own_things.models["Corner clip"], sets=1))

    remove(own_things.factory)

    with own_things.factory() as session:
        states = {row.model_id: row.state for row in session.scalars(select(ProjectRow))}
        assert sorted(states.values()) == ["open", "stopped"]
        assert states[own_things.models["Corner clip"]] == "open"


def test_the_sample_plan_goes_with_what_it_reserved(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)
    scene.start_label()
    mark_loaded(session, NOTHING_MADE, [])
    shown = removal.preview(session)
    assert (shown.has_sample_plan, shown.added) == (True, ())

    removal.remove(session, shown.seen)

    rows = every_row(session)
    for table in ("planner_plans", "planner_projects", "planner_runs", "spools_reservations"):
        assert rows[table] == {}, table


def test_an_own_plan_with_a_sample_model_goes_and_frees_the_own_spools(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D9, "Removing": the plan goes, and is named first. The project is stopped, not deleted."""
    scene = accepted_plan(session, monkeypatch)
    # The same plan for the owner's own printer: his spools and his planned prints.
    session.execute(update(Spool).values(simulated=False))
    session.execute(update(ReservationRow).values(simulated=False))

    for table in (PlanRow, PlanRunRow, RunRow):
        session.execute(update(table).values(is_demo=False))

    session.expire_all()
    mark_loaded(session, NOTHING_MADE, [])
    net_g, reserved_g, _ = scene.amounts("White")
    assert reserved_g > 0
    shown = removal.preview(session)
    assert [(one.kind, one.name) for one in shown.added] == [("plan", "NAS enclosure")]

    removal.remove(session, shown.seen)

    assert scene.amounts("White") == (net_g, Decimal(0), net_g)
    assert session.scalars(select(PlanRow.state)).all() == ["removed"]
    assert session.scalars(select(ProjectRow.state)).all() == ["stopped"]


def test_an_own_print_of_the_sample_plan_keeps_its_project_and_removing_goes_twice(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    follow(monkeypatch, is_demo=True)
    load_demo(session)
    kept_runs = set()

    # Loaded and removed again: the print of the first time is no obstacle for the second.
    for time in range(2):
        plan = plan_store.accepted_plan(session)
        assert plan is not None and plan.is_demo
        run = plan.runs[time]
        spool_id = run.lines[0].spool_id
        assert spool_id is not None
        logged = attempts.log(
            session,
            OWNER,
            NewAttempt(
                AttemptState.SUCCEEDED,
                plate_id=run.plate_id,
                planned_run_id=run.run_id,
                started_at=at("2026-01-15 19:16"),
                ended_at=at("2026-01-15 20:16"),
                form=Confirmation(
                    result=OwnerResult.GOOD,
                    lines=(UsageLine(spool_id, 1, Decimal(1), Provenance.MANUAL),),
                ),
            ),
            f"own print {time}",
        )
        # As a print of the owner's own printer is stored.
        session.get_one(Attempt, logged.id).simulated = False
        session.flush()
        kept_runs.add(run.run_id)
        shown = removal.preview(session)
        assert shown.has_sample_plan

        removal.remove(session, shown.seen)

        assert plan_store.accepted_plan(session) is None
        assert session.scalars(select(PlanRow.id)).all() == []
        assert session.scalars(select(ReservationRow.id)).all() == []
        assert session.get_one(Attempt, logged.id).planned_run_id == run.run_id
        states = session.scalars(select(ProjectRow.state)).all()
        assert states == ["stopped"] * (time + 1)
        assert kept_runs <= set(session.scalars(select(RunRow.id)))

        with pytest.raises(ConflictError) as refusal:
            removal.remove(session, shown.seen)

        assert refusal.value.code == "demo_not_loaded"
        load_demo(session)


def test_a_reminder_about_a_sample_spool_goes_and_an_own_one_stays(session: Session) -> None:
    load_demo(session)
    own = spools.add_spool(
        session,
        OWNER,
        NewSpool(SpoolDescription("Own", "PETG"), NewReading(rough_net_g=Decimal(500))),
    )

    for spool_id in (own, spool_id_of(SPOOLS[0])):
        session.add(ReminderRow(attempt_id=uuid4(), spool_id=spool_id))

    removal.remove(session, removal.preview(session).seen)

    assert session.scalars(select(ReminderRow.spool_id)).all() == [own]


def test_hours_of_the_owner_stay(session_factory: sessionmaker[Session]) -> None:
    load(session_factory)

    with session_factory() as session:
        assert planner.count_demo(session).has_sample_hours

    remove(session_factory)

    with session_factory() as session:
        assert not planner.count_demo(session).has_sample_hours
        assert library.ranked_models(session, LibraryQuery(include_archived=True)).model_ids == ()
        assert not spools.list_stock(session)
        # Nothing of a sample is left in any table.
        left = {name: rows for name, rows in every_row(session).items() if rows}
        assert set(left) <= {"planner_settings", "storage_data_mark", "ai_controls"}


def test_a_revision_the_owner_added_is_named(session_factory: sessionmaker[Session]) -> None:
    load(session_factory)

    with session_factory.begin() as session:
        hook = sample(session, "Headphone hook")
        [part] = library.model_context(session, hook).parts
        library.add_revision(session, OWNER, NewRevision(part.part_id, "mine"))

    with session_factory() as session:
        [shown] = removal.preview(session).added

    assert (shown.name, shown.revisions) == ("Headphone hook", 1)


# --- At the same moment ---------------------------------------------------------------------------


def test_what_the_owner_makes_while_it_loads_is_his(session_factory: sessionmaker[Session]) -> None:
    """The page says "You can go on with something else", and loading is one long transaction."""

    def owner_goes_on(done: int) -> None:
        if done != 5:
            return

        with session_factory.begin() as session:
            library.create_saved_search(session, OWNER, "Gifts", SavedFilters(materials=("PLA",)))
            library.create_collection(session, OWNER, "Empty shelf")
            library.create_tag(session, OWNER, "someday")

    with session_factory.begin() as session:
        load_demo(session, owner_goes_on)

    remove(session_factory)

    with session_factory() as session:
        assert session.scalars(select(SavedSearch.name)).all() == ["Gifts"]
        assert session.scalars(select(Collection.name)).all() == ["Empty shelf"]
        assert session.scalars(select(TagName.label)).all() == ["someday"]


def weighs_a_sample(session: Session) -> None:
    reading = NewReading(gross_g=Decimal(700), measured_at=utc_now())
    spools.record_reading(session, OWNER, spool_id_of(SPOOLS[4]), reading)


def adds_a_file_to_a_sample(session: Session) -> None:
    add_file(session, sample(session, "Fan guard"), "mine.stl", b"solid mine\nendsolid mine\n")


@pytest.mark.parametrize("owner_saves", [weighs_a_sample, adds_a_file_to_a_sample])
def test_what_the_owner_saves_during_the_removal_is_shown_first(
    session_factory: sessionmaker[Session], owner_saves: Callable[[Session], None]
) -> None:
    load(session_factory)

    with session_factory() as session:
        seen = removal.preview(session).seen

    with pytest.raises(ConflictError) as refusal:
        remove_while(session_factory, seen, owner_saves)

    assert refusal.value.code == "demo_changed"

    with session_factory() as session:
        assert len(removal.preview(session).added) == 1

    remove(session_factory)


def test_an_own_plan_accepted_during_the_removal_is_named_first(
    session: Session, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)
    plan_id = scene.plan_id
    assert plan_id is not None

    for table in (PlanRow, PlanRunRow, RunRow):
        session.execute(update(table).values(is_demo=False))

    plan_rows.close(session, plan_id, PlanState.REMOVED, utc_now())
    mark_loaded(session, NOTHING_MADE, [])
    seen = removal.preview(session).seen
    session.commit()

    def accepts(owner: Session) -> None:
        plan_store.lock_planner(owner)
        plan_rows.open_again(owner, plan_id, PlanState.ACCEPTED)

    with pytest.raises(ConflictError) as refusal:
        remove_while(session_factory, seen, accepts)

    assert refusal.value.code == "demo_changed"

    with session_factory() as later:
        assert [one.kind for one in removal.preview(later).added] == ["plan"]


# --- Which printer is watched ---------------------------------------------------------------------


def one_round(factory: sessionmaker[Session]) -> None:
    worker = Observation()
    worker.run(factory)
    worker.close()


def test_an_empty_library_gets_no_recorded_printer(
    client: TestClient, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """D9: after setup with an empty library the source is Off, whatever the installation says."""
    monkeypatch.setenv("FILAMENTRY_REPLAY_URL", "http://replay.internal.test:8793")
    monkeypatch.setenv("FILAMENTRY_DEMO", "true")
    get_settings.cache_clear()

    one_round(session_factory)

    with session_factory() as session:
        assert session.scalar(select(func.count(Printer.id))) == 0
        assert session.scalar(select(func.count(Attempt.id))) == 0

    state = client.get("/api/v1/printer/demo-state").json()
    assert (state["demo_data_loaded"], state["printer_source"]) == (False, "off")


def test_beside_an_own_printer_the_recording_does_not_play(
    recorded: Workshop, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D9, "Yours is never touched": it stays the source, no simulated printer starts."""
    monkeypatch.setenv("FILAMENTRY_CC2_ENABLED", "true")
    monkeypatch.setenv("FILAMENTRY_CC2_HOST", "printer.internal.test")
    monkeypatch.setenv("FILAMENTRY_CC2_ACCESS_CODE", "synthetic")
    get_settings.cache_clear()
    asked: list[str] = []
    monkeypatch.setattr(Observation, "_observe", lambda self, factory, spec: asked.append(spec.key))

    one_round(recorded.factory)

    with recorded.factory() as session:
        watched = session.scalars(select(Printer).where(Printer.configured)).all()
        assert [one.simulated for one in watched] == [False]
        assert asked == [one.key for one in watched]
