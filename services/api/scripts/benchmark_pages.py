"""Measure the four main pages on disposable PostgreSQL data.

From services/api, with the test dependencies installed and FILAMENTRY_TEST_DATABASE_URL
set to the project's PostgreSQL test server:

    python scripts/benchmark_pages.py

The script creates and drops its own migrated database, like the PostgreSQL tests. By
default it measures for 45 seconds after seeding. Use --seconds 0 for a single pass.
The timings include the API and response serialization through ASGI TestClient. They
exclude browser rendering and network transfer. The 200 ms target prints a warning.
"""

import argparse
import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from math import ceil, isfinite
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any
from uuid import UUID, uuid4

import numpy as np
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, event, insert, make_url, text
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.core.database import get_engine, get_session_factory
from filamentry.core.settings import get_settings
from filamentry.core.signals import Provenance
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, EstimateState, NewPlate, PlateContent
from filamentry.imports.parsing.preview import PreviewNode, write_glb
from filamentry.library import storage
from filamentry.library.contracts import DerivativeKind, FileRole, FitResult, PrintOutcome
from filamentry.library.models import (
    Derivative,
    FileFacts,
    Model,
    ModelFile,
    Part,
    PrintRecord,
    Revision,
    SearchWord,
    StoredFile,
)
from filamentry.library.text import words
from filamentry.main import create_app
from filamentry.planner import plan_store
from filamentry.planner import service as planner
from filamentry.planner.contracts import HourLine
from filamentry.planner.engine.reserve import reserve_grams
from filamentry.planner.models import ProjectPlateRow, ProjectRow, RunRow
from filamentry.planner.plan_contracts import (
    Cause,
    CauseCode,
    NewPlan,
    PlanBasis,
    PlanLine,
    PlanMadeWith,
    PlanRun,
    PlanTotals,
)
from filamentry.planner.problem.build import reserve_policy
from filamentry.printer.contracts import AttemptOrigin, AttemptState, OwnerResult
from filamentry.printer.models import Attempt, AttemptContentRow
from filamentry.printer.saved_form import as_stored
from filamentry.spools import service as spools
from filamentry.spools.administration import EntryKind
from filamentry.spools.contracts import ReservationLine, UsageLine
from filamentry.spools.models import (
    AttemptUsage,
    LedgerEntry,
    SettlementLine,
    SettlementRow,
    Spool,
    WeighIn,
)

API_ROOT = Path(__file__).resolve().parents[1]
MODEL_COUNT = 2_000
FILES_PER_MODEL = 3
SPOOL_COUNT = 80
PRINT_COUNT = 1_500
PROJECT_COUNT = 32
PLAN_SIZE = 24
TARGET_MS = 200
COLOURS = ("Black", "White", "Blue", "Green")
ESTIMATE_G = Decimal("12.5")
STORAGE_FOLDERS = ("originals", "derived", "cache", "pictures", "watched", "backups")

# One small mesh for the synthetic originals. The file names make their hashes distinct.
_MESH = """solid test{number}
facet normal 0 0 1
  outer loop
    vertex 0 0 0
    vertex 20 0 0
    vertex 0 20 1
  endloop
endfacet
endsolid test{number}
"""


@dataclass(frozen=True)
class TestModel:
    model: UUID
    part: UUID
    revision: UUID
    cover: UUID
    name: str
    colour: str


@dataclass(frozen=True)
class Route:
    name: str
    path: str
    params: tuple[tuple[str, str], ...] = ()
    method: str = "GET"


@dataclass(frozen=True)
class Sample:
    milliseconds: float
    queries: int
    size: int
    status: int


@contextmanager
def test_database(server_url: str, root: Path) -> Iterator[None]:
    name = f"filamentry_benchmark_{uuid4().hex[:12]}"
    target = make_url(server_url).difference_update_query(["dbname"]).set(database=name)
    url = target.render_as_string(hide_password=False)
    server = create_engine(server_url, isolation_level="AUTOCOMMIT", hide_parameters=True)

    try:
        with server.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{name}"')

        try:
            os.environ["ALEMBIC_DATABASE_URL"] = url
            os.environ["FILAMENTRY_DATABASE_URL"] = url
            os.environ["FILAMENTRY_ENVIRONMENT"] = "test"
            os.environ["FILAMENTRY_AUTH_ENABLED"] = "false"
            os.environ["FILAMENTRY_DEMO"] = "false"
            os.environ["FILAMENTRY_AI_PROVIDER"] = "off"
            os.environ["FILAMENTRY_CC2_ENABLED"] = "false"
            os.environ["FILAMENTRY_REPLAY_URL"] = ""
            os.environ["FILAMENTRY_LOG_LEVEL"] = "WARNING"

            for name_of_folder in STORAGE_FOLDERS:
                folder = root / name_of_folder
                folder.mkdir()
                os.environ[f"FILAMENTRY_{name_of_folder.upper()}_DIR"] = str(folder)

            get_settings.cache_clear()
            with get_engine().connect() as connection:
                if connection.scalar(text("SELECT current_database()")) != name:
                    raise RuntimeError("The connection is not to the disposable benchmark database")

            config = Config(str(API_ROOT / "alembic.ini"))
            config.set_main_option("script_location", str(API_ROOT / "migrations"))
            command.upgrade(config, "head")
            yield
        finally:
            get_engine().dispose()
            with server.connect() as connection:
                connection.exec_driver_sql(f'DROP DATABASE "{name}" WITH (FORCE)')
    finally:
        server.dispose()


def seed_library(session: Session, now: datetime) -> list[TestModel]:
    models = [
        TestModel(
            uuid4(),
            uuid4(),
            uuid4(),
            uuid4(),
            f"Synthetic {'bracket' if number % 4 == 0 else 'holder'} {number + 1}",
            COLOURS[number % len(COLOURS)],
        )
        for number in range(MODEL_COUNT)
    ]
    session.execute(
        insert(Model),
        [
            {
                "id": one.model,
                "name": one.name,
                "is_demo": False,
                "description": "A generated shape for the API benchmark.",
                "creator": f"Synthetic maker {1 + number % 40}",
                "last_opened_at": now - timedelta(minutes=number) if number < 100 else None,
                "favourited_at": now if number % 7 == 0 else None,
                "archived_at": now if number % 41 == 40 else None,
                "created_at": now - timedelta(days=number % 365),
            }
            for number, one in enumerate(models)
        ],
    )
    session.execute(
        insert(Part),
        [
            {
                "id": one.part,
                "model_id": one.model,
                "kind": "needed",
                "quantity": 1,
                "position": 0,
                "filaments": [{"material": "PLA", "colour_name": one.colour}],
            }
            for one in models
        ],
    )
    session.execute(
        insert(Revision),
        [
            {"id": one.revision, "part_id": one.part, "label": "1", "fit": FitResult.UNTESTED}
            for one in models
        ],
    )
    session.execute(
        insert(SearchWord),
        [
            {"model_id": one.model, "field": "name", "value": one.name, "word": word}
            for one in models
            for word in dict.fromkeys(words(one.name))
        ],
    )

    thumbnail = storage.derived_path("benchmark.png")
    Image.new("RGB", (192, 144), (95, 119, 132)).save(thumbnail)
    node = PreviewNode(
        "Synthetic mesh",
        np.array([(0, 0, 0), (20, 0, 0), (0, 20, 1)], dtype=np.float64),
        np.array([(0, 1, 2)], dtype=np.int64),
    )
    write_glb(storage.derived_path("benchmark.glb"), [node], "mm", simplified=False)
    stored: list[dict[str, Any]] = []
    references: list[dict[str, Any]] = []
    geometry: list[dict[str, Any]] = []

    for number, one in enumerate(models):
        for copy in range(FILES_PER_MODEL):
            file_id = one.cover if copy == 0 else uuid4()
            data = _MESH.format(number=number * FILES_PER_MODEL + copy).encode()
            digest = sha256(data).hexdigest()
            path = storage.original_path(digest)
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)
            stored.append({"id": file_id, "sha256": digest, "size_bytes": len(data)})
            references.append(
                {
                    "model_id": one.model,
                    "stored_file_id": file_id,
                    "revision_id": one.revision,
                    "display_name": f"{one.name} {copy + 1}.stl",
                    "role": FileRole.MODEL,
                    "is_cover": copy == 0,
                }
            )
            geometry.append(
                {
                    "stored_file_id": file_id,
                    "size_x": 20,
                    "size_y": 20,
                    "size_z": 1,
                    "unit": "mm",
                    "is_closed": False,
                    "triangle_count": 1,
                }
            )

    session.execute(insert(StoredFile), stored)
    session.execute(insert(ModelFile), references)
    session.execute(insert(FileFacts), geometry)
    session.execute(
        insert(Derivative),
        [
            {
                "stored_file_id": one.cover,
                "kind": kind,
                "path": path,
                "media_type": mime,
                "details": {},
            }
            for one in models
            for kind, path, mime in (
                (DerivativeKind.THUMBNAIL, "benchmark.png", "image/png"),
                (DerivativeKind.PREVIEW_MESH, "benchmark.glb", "model/gltf-binary"),
            )
        ],
    )

    return models


def seed_spools(session: Session, now: datetime) -> list[UUID]:
    ids = [uuid4() for _ in range(SPOOL_COUNT)]
    session.execute(
        insert(Spool),
        [
            {
                "id": spool,
                "code": f"S-{number + 1:02d}",
                "label": f"Synthetic spool {number + 1}",
                "material": "PLA",
                "colour_name": COLOURS[number % len(COLOURS)],
                "stock_revision": 1,
                "simulated": False,
                "bought_net_g": 1_000,
                "price": Decimal("23.50"),
            }
            for number, spool in enumerate(ids)
        ],
    )
    measured = now - timedelta(days=20)
    session.execute(
        insert(WeighIn),
        [
            {
                "spool_id": spool,
                "stated_net_g": 850,
                "measured_at": measured,
                "place_at": measured,
            }
            for spool in ids[:-8]
        ],
    )

    return ids


def seed_prints(
    session: Session, models: list[TestModel], spool_ids: list[UUID], now: datetime
) -> None:
    attempts: list[dict[str, Any]] = []
    contents: list[dict[str, Any]] = []
    prints: list[dict[str, Any]] = []
    usages: list[dict[str, Any]] = []
    settlements: list[dict[str, Any]] = []
    lines: list[dict[str, Any]] = []
    ledger: list[dict[str, Any]] = []

    for number in range(PRINT_COUNT):
        one = models[0 if number % 30 == 0 else number]
        attempt_id, settlement_id, line_id = uuid4(), uuid4(), uuid4()
        ended = now - timedelta(hours=2 + number * 2)
        started = ended - timedelta(minutes=35)
        spool = spool_ids[(number % (SPOOL_COUNT - 8)) // 4 * 4 + COLOURS.index(one.colour)]
        label = f"{one.name}, print {number + 1}"
        grams = Decimal("13.2")
        attempts.append(
            {
                "id": attempt_id,
                "label": label,
                "origin": AttemptOrigin.MANUAL,
                "state": AttemptState.SUCCEEDED,
                "owner_result": OwnerResult.GOOD,
                "confirmed_at": ended,
                "started_at": started,
                "ended_after": ended,
                "ended_by": ended,
                "elapsed_s": 2100,
                "reported_to_library": True,
                "contents_known": True,
                "usage_confirmed": True,
                "settlement_complete": True,
                "settlement_number": 1,
                "usage_lines": as_stored((UsageLine(spool, 1, grams, Provenance.MANUAL),)),
            }
        )
        contents.append(
            {
                "attempt_id": attempt_id,
                "revision_id": one.revision,
                "model_name": one.name,
                "revision_label": "1",
                "copies": 1,
                "good": 1,
                "failed": 0,
            }
        )
        prints.append(
            {
                "attempt_id": attempt_id,
                "model_id": one.model,
                "revision_id": one.revision,
                "outcome": PrintOutcome.SUCCESS,
                "copies": 1,
                "copies_good": 1,
                "copies_failed": 0,
                "finished_at": ended,
                "material": "PLA",
                "colour_name": one.colour,
                "grams": grams,
                "grams_provenance": Provenance.MANUAL,
                "duration_s": 2100,
                "simulated": False,
            }
        )
        usages.append(
            {
                "attempt_id": attempt_id,
                "label": label,
                "simulated": False,
                "settlement_number": 1,
                "started_at": started,
                "effective_at": ended,
                "reported_started_at": started,
                "reported_ended_after": ended,
                "reported_ended_by": ended,
                "result": OwnerResult.GOOD,
            }
        )
        settlements.append(
            {
                "id": settlement_id,
                "attempt_id": attempt_id,
                "number": 1,
                "started_at": started,
                "effective_at": ended,
                "created_at": ended,
            }
        )
        lines.append(
            {
                "id": line_id,
                "attempt_id": attempt_id,
                "settlement_id": settlement_id,
                "spool_id": spool,
                "channel": 1,
                "grams": grams,
                "provenance": Provenance.MANUAL,
                "began_at": started,
                "created_at": ended,
            }
        )
        ledger.append(
            {
                "spool_id": spool,
                "kind": EntryKind.USAGE,
                "grams": -grams,
                "began_at": started,
                "occurred_at": ended,
                "created_at": ended,
                "provenance": Provenance.MANUAL,
                "settlement_line_id": line_id,
            }
        )

    session.execute(insert(Attempt), attempts)
    session.execute(insert(AttemptContentRow), contents)
    session.execute(insert(PrintRecord), prints)
    session.execute(insert(AttemptUsage), usages)
    session.execute(insert(SettlementRow), settlements)
    session.execute(insert(SettlementLine), lines)
    session.execute(insert(LedgerEntry), ledger)


def seed_plan(
    session: Session, models: list[TestModel], spool_ids: list[UUID], now: datetime
) -> None:
    runs: list[PlanRun] = []
    held: list[ReservationLine] = []
    defaults = planner.get_preferences(session)
    hours = (HourLine("07:00", "23:00"),)
    planner.save_preferences(
        session,
        OWNER,
        replace(defaults, weekday_hours=hours, weekend_hours=hours),
        version=defaults.version,
    )
    settings = planner.get_preferences(session)
    grams_held = reserve_grams(ESTIMATE_G, reserve_policy(settings))

    if grams_held is None:
        raise RuntimeError("The synthetic plate's estimate should give a reservation")

    duration = 1800

    for number, one in enumerate(models[:PROJECT_COUNT]):
        project, run = uuid4(), uuid4()
        plate = imports.create_plate(
            session,
            OWNER,
            NewPlate(
                model_id=one.model,
                name=f"Plate {number + 1}",
                slicer_plate_id="01",
                contents=(PlateContent(one.revision, 1),),
                channels=(ChannelRequirement(1, "PLA", one.colour, None, ESTIMATE_G),),
                total_grams=ESTIMATE_G,
                duration_s=duration,
            ),
        )
        session.add(ProjectRow(id=project, model_id=one.model, sets=1))
        session.flush()
        session.add_all(
            [
                ProjectPlateRow(project_id=project, plate_id=plate, copies=1, position=0),
                RunRow(id=run, project_id=project, plate_id=plate, copy_number=1, is_demo=False),
            ]
        )

        if number >= PLAN_SIZE:
            continue

        spool = spool_ids[number]
        starts = now + timedelta(hours=number + 1)
        ends = starts + timedelta(seconds=duration)
        figures = imports.plate_requirements(session, [plate])[plate]
        runs.append(
            PlanRun(
                run_id=run,
                plate_id=plate,
                project_id=project,
                copy_number=1,
                try_number=1,
                is_demo=False,
                place=number + 1,
                starts_at=starts,
                ends_at=ends,
                off_bed_at=ends + timedelta(minutes=5),
                estimate_id=figures.estimate_id,
                estimate_state=EstimateState.CURRENT,
                duration_s=duration,
                lines=(PlanLine(1, spool, 1, None, ESTIMATE_G, grams_held),),
            )
        )
        held.append(
            ReservationLine(run, spool, 1, grams_held, ESTIMATE_G, Provenance.MANUAL, one.name)
        )

    plan = NewPlan(
        causes=(Cause(CauseCode.FIRST_PLAN),),
        basis=PlanBasis("synthetic benchmark", {}),
        made_with=PlanMadeWith(settings.version, settings),
        totals=PlanTotals(
            plates_planned=PLAN_SIZE,
            plates_total=PLAN_SIZE,
            reserved_g=grams_held * PLAN_SIZE,
            print_s=duration * PLAN_SIZE,
            last_print_ends_at=runs[-1].ends_at,
            off_bed_at=runs[-1].off_bed_at,
        ),
        runs=tuple(runs),
        is_proven=True,
        is_demo=False,
        draft_version=0,
    )
    plan_store.lock_planner(session)
    plan_id = plan_store.store_proposal(session, plan, now)
    spools.replace_reservations(session, OWNER, release_runs=[], reserve=held)
    plan_store.mark_accepted(session, plan_id, now)


def page_routes(models: list[TestModel], spool_id: UUID) -> list[Route]:
    model = models[0]
    facts = tuple(("model_ids", str(one.model)) for one in models[:24])

    return [
        Route("Shell session", "/auth/session"),
        Route("Shell printer status", "/printer/status"),
        Route("Shell demo state", "/printer/demo-state"),
        Route("Shell storage status", "/storage/state"),
        Route("Shell alert summary", "/alerts/summary"),
        Route("Shell AI settings", "/ai/settings"),
        Route("Library first page", "/catalogue/models", (("limit", "24"),)),
        Route("Library deep page", "/catalogue/models", (("offset", "1800"),)),
        Route("Library search", "/catalogue/models", (("text", "bracket"),)),
        Route("Library contents", "/catalogue/contents"),
        Route("Library choices", "/catalogue/choices"),
        Route("Library tile facts", "/catalogue/facts", facts),
        Route("Library suggestions", "/catalogue/suggestions", (("text", "brac"),)),
        Route("Library recent searches", "/library/recent-searches"),
        Route("Library grams", "/catalogue/grams", (("max_grams", "20"),)),
        Route("Library spool fit", "/catalogue/fits"),
        Route("Library loaded spools", "/catalogue/slots"),
        Route("Library saved searches", "/library/saved-searches"),
        Route("Library tags", "/library/tags"),
        Route("Library import progress", "/imports/progress"),
        Route("Library thumbnail", f"/library/files/{model.cover}/thumbnail"),
        Route("Model page", f"/catalogue/models/{model.model}/page"),
        Route("Model opened", f"/library/models/{model.model}/opened", method="POST"),
        Route("Model record", f"/library/models/{model.model}"),
        Route("Model files", f"/catalogue/models/{model.model}/files"),
        Route("Model 3D preview", f"/library/files/{model.cover}/preview"),
        Route("Model print history", f"/printer/models/{model.model}/prints", (("limit", "200"),)),
        Route("Model plates", f"/imports/models/{model.model}/plates"),
        Route("Model plate figures", f"/imports/models/{model.model}/plate-figures"),
        Route("Model revision plates", f"/imports/revisions/{model.revision}/plates"),
        Route("Model AI suggestions", f"/ai/models/{model.model}/suggestions"),
        Route("Model AI summary", f"/ai/models/{model.model}/summary"),
        Route("Filament spools", "/filament"),
        Route("Filament narrowed", "/filament", (("material", "PLA"), ("colour", "Black"))),
        Route("Filament slots", "/filament/slots"),
        Route("Filament spool detail", f"/filament/spools/{spool_id}"),
        Route("Filament spool record", f"/spools/{spool_id}"),
        Route("Filament spool history", f"/filament/spools/{spool_id}/history"),
        Route("Planner accepted page", "/planner/page"),
        Route("Planner plates", "/planner/plates", (("limit", "200"),)),
        Route("Planner projects", "/planner/items"),
        Route("Model open builds", "/planner/projects", (("sort", "newest"), ("limit", "200"))),
        Route(
            "Model finished builds",
            "/planner/projects",
            (("show", "finished"), ("sort", "newest"), ("limit", "200")),
        ),
        Route("Planner settings", "/planner/settings"),
    ]


def measure(routes: list[Route], seconds: float) -> None:
    engine = get_engine()
    queries = 0

    def count(*args: object) -> None:
        nonlocal queries
        queries += 1

    results: dict[str, list[Sample]] = {route.name: [] for route in routes}
    event.listen(engine, "before_cursor_execute", count)

    try:
        with TestClient(create_app(), raise_server_exceptions=False) as client:
            deadline = perf_counter() + seconds

            while True:
                for route in routes:
                    queries = 0
                    started = perf_counter()
                    response = client.request(
                        route.method, "/api/v1" + route.path, params=route.params
                    )
                    elapsed = (perf_counter() - started) * 1_000

                    results[route.name].append(
                        Sample(elapsed, queries, len(response.content), response.status_code)
                    )

                if perf_counter() >= deadline:
                    break
    finally:
        event.remove(engine, "before_cursor_execute", count)

    print(
        f"{'Route':28} {'N':>3} {'first ms':>9} {'p50 ms':>8} {'p95 ms':>8} "
        f"{'max ms':>8} {'SQL max':>8} {'bytes max':>10}"
    )
    has_errors = False

    for route in routes:
        samples = results[route.name]
        times = sorted(sample.milliseconds for sample in samples)
        p95 = times[ceil(0.95 * len(times)) - 1]
        flags = ["over target"] if times[-1] > TARGET_MS else []
        statuses = sorted({sample.status for sample in samples if not 200 <= sample.status < 300})

        if statuses:
            has_errors = True
            flags.extend(f"HTTP {status}" for status in statuses)

        notes = "  " + ", ".join(flags) if flags else ""
        print(
            f"{route.name:28} {len(times):3} {samples[0].milliseconds:9.1f} "
            f"{median(times):8.1f} {p95:8.1f} {times[-1]:8.1f} "
            f"{max(sample.queries for sample in samples):8} "
            f"{max(sample.size for sample in samples):10}{notes}"
        )

    if has_errors:
        raise SystemExit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--seconds", type=float, default=45, help="measurement window after seeding"
    )
    args = parser.parse_args()
    url = os.environ.get("FILAMENTRY_TEST_DATABASE_URL")

    if not isfinite(args.seconds) or args.seconds < 0:
        parser.error("--seconds must be a finite, non-negative number")

    if not url:
        parser.error("FILAMENTRY_TEST_DATABASE_URL must point to the PostgreSQL test server")

    logging.getLogger("httpx").setLevel(logging.WARNING)

    with (
        TemporaryDirectory(prefix="filamentry-benchmark-") as directory,
        test_database(url, Path(directory)),
    ):
        now = utc_now()

        with get_session_factory().begin() as session:
            models = seed_library(session, now)
            spool_ids = seed_spools(session, now)
            seed_prints(session, models, spool_ids, now)
            seed_plan(session, models, spool_ids, now)

        with get_engine().begin() as connection:
            connection.execute(text("ANALYZE"))

        print(
            f"{MODEL_COUNT:,} models, {MODEL_COUNT * FILES_PER_MODEL:,} files, "
            f"{SPOOL_COUNT} spools, {PRINT_COUNT:,} prints, {PLAN_SIZE} accepted plan plates",
            flush=True,
        )
        measure(page_routes(models, spool_ids[0]), args.seconds)


if __name__ == "__main__":
    main()
