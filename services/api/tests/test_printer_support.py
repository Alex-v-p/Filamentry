"""Shared helpers of the printer tests: the handover replay in process, a scripted printer and
stand-ins for the modules that are built alongside this one."""

import importlib.util
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qs
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.alerts.models import Finding, Incident
from filamentry.core.clock import utc_now
from filamentry.core.settings import get_settings
from filamentry.core.signals import Provenance, Reading, SignalState
from filamentry.imports import service as imports
from filamentry.imports.contracts import (
    ChannelRequirement,
    PlateContent,
    PlateReadiness,
    PlateRequirement,
)
from filamentry.library import service as library
from filamentry.library.contracts import FitNote
from filamentry.printer import registry, replay, signals
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import (
    CameraFrame,
    Capability,
    CapabilitySupport,
    ObservedJob,
    PrinterObservation,
    PrinterStatus,
    ProviderDescription,
)
from filamentry.printer.models import Attempt, Printer
from filamentry.printer.observer import Observation, sync_printers
from filamentry.spools import service as spools
from filamentry.spools.contracts import (
    AttemptCost,
    AttemptUsageReport,
    LineEffect,
    ReservationNote,
    SettledLine,
    SettledUsageLine,
    Settlement,
    SettlementResult,
    SlotAssignment,
    SlotKind,
)
from filamentry.spools.print_contracts import PrintReport, VoidedUsage, VoidReason
from tests.conftest import HANDOVER_FIXTURES
from tests.demo_loaded import demo_counts_as_loaded

START = datetime(2026, 1, 15, 17, tzinfo=UTC)


@pytest.fixture(autouse=True)
def printer_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("FILAMENTRY_PRINTER_REPLAY_STEP_S", "0")
    get_printer_settings.cache_clear()
    yield
    get_printer_settings.cache_clear()


def _handover_adapter() -> Any:
    path = HANDOVER_FIXTURES.parent / "mock" / "adapter.py"
    spec = importlib.util.spec_from_file_location("handover_adapter", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    return module


@pytest.fixture
def replay_requests(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    """Serves the handover replay without a network and records what was asked."""
    adapter = _handover_adapter()
    requests: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        query = parse_qs(request.url.query.decode())
        status, data, headers = adapter.route(request.method, request.url.path, query, {}, {})

        if isinstance(data, bytes):
            return httpx.Response(status, content=data, headers=headers)

        return httpx.Response(status, json=data, headers=headers)

    monkeypatch.setenv("FILAMENTRY_REPLAY_URL", "http://replay.internal.test:8793")
    demo_counts_as_loaded(monkeypatch)
    # The database fixtures have already read the settings.
    get_settings.cache_clear()
    monkeypatch.setattr(
        replay,
        "_client",
        lambda url, settings: httpx.Client(base_url=url, transport=httpx.MockTransport(answer)),
    )

    return requests


def follow_the_demo(bench: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    """Makes the scripted printer the recorded demo, and the demo the source the app follows."""
    monkeypatch.setenv("FILAMENTRY_REPLAY_URL", "http://replay.internal.test:8793")
    demo_counts_as_loaded(monkeypatch)
    get_settings.cache_clear()
    bench.printer.simulated = True


def reading(value: Any, at: datetime, state: SignalState = SignalState.FRESH) -> Reading[Any]:
    return Reading(state=state, value=value, observed_at=at, provenance=Provenance.OBSERVED)


def look(
    seconds: int,
    status: PrinterStatus | None = PrinterStatus.PRINTING,
    *,
    job: str | None = "job-1",
    label: str | None = "Bracket",
    progress: float | None = 10,
    remaining: int | None = None,
    nozzle: float | None = 230,
    sha256: str | None = None,
) -> PrinterObservation:
    """One observation ``seconds`` after the start; ``status`` None is a telemetry gap."""
    at = START + timedelta(seconds=seconds)
    state = SignalState.FRESH if status is not None else SignalState.UNAVAILABLE
    observed_job = None

    if status not in (None, PrinterStatus.IDLE):
        observed_job = ObservedJob(
            external_id=job, label=label, nominal_duration_s=3600, payload_sha256=sha256
        )

    return PrinterObservation(
        observation_key=f"look:{seconds}",
        observed_at=at,
        status=reading(status, at, state),
        job=observed_job,
        progress_pct=reading(progress, at, state),
        remaining_s=reading(remaining, at, state),
        nozzle_c=reading(nozzle, at, state),
        bed_c=reading(70, at, state),
        channels=reading(None, at, state),
    )


def picture(seconds: int, content: str, *, media_type: str = "image/png") -> CameraFrame:
    data = b"\x89PNG\r\n\x1a\n" + content.encode()

    return CameraFrame(
        received_at=START + timedelta(seconds=seconds),
        device_time=None,
        media_type=media_type,
        data=data,
        frame_key=content,
        simulated=False,
    )


@dataclass
class ScriptedPrinter:
    """A provider that says exactly what the test tells it to."""

    next_look: PrinterObservation | Exception | None = None
    next_frame: CameraFrame | None = None
    simulated: bool = False

    def describe(self) -> ProviderDescription:
        return ProviderDescription(
            provider="scripted",
            display_name="Test printer",
            verified_hardware=False,
            simulated=self.simulated,
            capabilities=dict.fromkeys(Capability, CapabilitySupport.SUPPORTED),
        )

    def observe(self) -> PrinterObservation:
        assert self.next_look is not None

        if isinstance(self.next_look, Exception):
            raise self.next_look

        return self.next_look

    def fetch_frame(self) -> CameraFrame | None:
        return self.next_frame

    def close(self) -> None:
        pass


@dataclass
class Bench:
    """Runs the observation loop against a scripted printer."""

    factory: sessionmaker[Session]
    printer: ScriptedPrinter
    loop: Observation = field(default_factory=Observation)
    # The looks have their own times, so the server's clock follows the newest one.
    clock_ahead: timedelta = timedelta(0)

    def server_now(self) -> datetime:
        return utc_now() + self.clock_ahead

    def see(
        self,
        observation: PrinterObservation | Exception,
        frame: CameraFrame | None = None,
    ) -> None:
        self.printer.next_look = observation
        self.printer.next_frame = frame

        if isinstance(observation, PrinterObservation):
            self.clock_ahead = observation.observed_at - utc_now()

        # A failed round backs off; the test does not wait for it.
        with self.factory.begin() as session:
            specs = registry.configured_printers(get_settings(), get_printer_settings())
            sync_printers(session, specs)

            for row in session.scalars(select(Printer)):
                row.retry_after = None
                row.camera_retry_after = None
                # Somebody has the page open, so every round has a picture.
                row.picture_wanted_at = self.server_now()

        self.loop.run(self.factory)


@pytest.fixture
def bench(session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> Bench:
    printer = ScriptedPrinter()

    def configured(*_: Any) -> list[registry.PrinterSpec]:
        return [registry.PrinterSpec("scripted", printer.describe(), lambda state: printer)]

    monkeypatch.setattr(registry, "PROVIDERS", (configured,))
    made = Bench(session_factory, printer)
    monkeypatch.setattr(signals, "utc_now", made.server_now)

    return made


@dataclass
class Others:
    """What the printer module told the other modules, and what they answer."""

    plates: dict[UUID, PlateRequirement] = field(default_factory=dict)
    candidates: list[Any] = field(default_factory=list)
    slots: dict[int, UUID] = field(default_factory=dict)
    settlements: list[Settlement] = field(default_factory=list)
    awaiting: list[UUID] = field(default_factory=list)
    linked: list[tuple[UUID, UUID]] = field(default_factory=list)
    unlinked: list[tuple[UUID, UUID]] = field(default_factory=list)
    voided: list[tuple[UUID, VoidReason]] = field(default_factory=list)
    facts: dict[UUID, list[Any]] = field(default_factory=dict)
    unknown_contents: dict[UUID, list[Any]] = field(default_factory=dict)
    fits: list[FitNote] = field(default_factory=list)
    reports: list[PrintReport] = field(default_factory=list)

    def add_plate(self, *revisions: tuple[UUID, int], grams: tuple[str | None, ...]) -> UUID:
        plate_id = uuid4()
        self.plates[plate_id] = PlateRequirement(
            plate_id=plate_id,
            slicer_project_id=None,
            model_file_id=None,
            estimate_id=None,
            model_id=uuid4(),
            contents=tuple(PlateContent(revision, copies) for revision, copies in revisions),
            unassigned_objects=(),
            contents_known=True,
            holds_older_version=False,
            slicer_plate_id="01",
            name="Plate 01",
            channels=tuple(
                ChannelRequirement(
                    channel=number,
                    material="PLA",
                    colour_name="Black",
                    colour_hex=None,
                    grams=None if value is None else Decimal(value),
                )
                for number, value in enumerate(grams, start=1)
            ),
            total_grams=None,
            duration_s=None,
            estimate_provenance=Provenance.SLICER,
            estimate_stale=False,
            grams_include_waste=None,
            readiness=PlateReadiness.ESTIMATED,
            slice_id=None,
            printer_model=None,
            nozzle_mm=None,
        )

        return plate_id


@pytest.fixture
def others(monkeypatch: pytest.MonkeyPatch) -> Others:
    fake = Others()

    def slots_at(session: Session, printer_id: UUID, at: datetime) -> list[SlotAssignment]:
        return [
            SlotAssignment(uuid4(), printer_id, SlotKind.FEEDER, channel, spool, START, None)
            for channel, spool in fake.slots.items()
        ]

    def settle(session: Session, actor: Any, settlement: Settlement) -> SettlementResult:
        fake.settlements.append(settlement)
        lines = tuple(
            SettledLine(
                line.spool_id,
                line.channel,
                line.grams,
                LineEffect.DEDUCTED,
                Decimal("100"),
                line.provenance,
                line.after_weigh_in_g,
            )
            for line in settlement.lines
        )
        complete = all(line.grams is not None and line.spool_id for line in settlement.lines)

        return SettlementResult(len(fake.settlements), True, complete, lines)

    def usage(session: Session, attempt_id: UUID) -> AttemptUsageReport:
        """What the last settlement of this print said."""
        number, last = next(
            (number, one)
            for number, one in reversed(list(enumerate(fake.settlements, start=1)))
            if one.attempt_id == attempt_id
        )
        complete = all(line.grams is not None and line.spool_id for line in last.lines)

        return AttemptUsageReport(
            attempt_id=attempt_id,
            planned_run_id=last.planned_run_id,
            settlement_number=number,
            simulated=last.simulated,
            complete=complete,
            lines=tuple(
                SettledUsageLine(
                    number,
                    START,
                    None,
                    line.spool_id,
                    line.channel,
                    line.grams,
                    line.provenance,
                    line.after_weigh_in_g,
                    line.part_after_unknown,
                )
                for line in last.lines
            ),
            history=(),
            cost=AttemptCost(known_cost=None, complete=False),
        )

    def unlink(session: Session, attempt: UUID, run: UUID, reservation: Any) -> ReservationNote:
        fake.unlinked.append((attempt, run))

        return ReservationNote()

    def void(session: Session, attempt: UUID, key: str, *, because: VoidReason) -> VoidedUsage:
        fake.voided.append((attempt, because))

        return VoidedUsage(changed=True, number=len(fake.settlements) + 1)

    def report_print(session: Session, report: PrintReport) -> bool:
        fake.reports.append(report)

        return True

    def record_prints(
        session: Session, attempt_id: UUID, facts: list[Any], *, unknown_contents: Any = ()
    ) -> None:
        fake.facts[attempt_id] = list(facts)
        fake.unknown_contents[attempt_id] = list(unknown_contents)

    monkeypatch.setattr(
        imports,
        "plate_requirements",
        lambda session, ids: {i: fake.plates[i] for i in ids if i in fake.plates},
    )
    monkeypatch.setattr(imports, "match_candidates", lambda session, hint: fake.candidates)
    monkeypatch.setattr(spools, "slots_at", slots_at)
    monkeypatch.setattr(spools, "settle_attempt", settle)
    monkeypatch.setattr(spools, "attempt_usage", usage)
    monkeypatch.setattr(spools, "lock_for_settlements", lambda session, runs, spool_ids: None)
    monkeypatch.setattr(
        spools, "await_settlement", lambda session, run, times: fake.awaiting.append(run)
    )
    monkeypatch.setattr(
        spools, "link_run", lambda session, attempt, run: fake.linked.append((attempt, run))
    )
    monkeypatch.setattr(spools, "unlink_run", unlink)
    monkeypatch.setattr(spools, "void_usage", void)
    monkeypatch.setattr(spools, "report_print", report_print)
    monkeypatch.setattr(library, "record_prints", record_prints)
    monkeypatch.setattr(library, "revision_refs", lambda session, ids: {})
    monkeypatch.setattr(
        library, "record_fit", lambda session, actor, note, **_: fake.fits.append(note)
    )
    monkeypatch.setattr(library, "values_changed_by_fit", lambda session, note: {})

    return fake


def attempts_of(factory: sessionmaker[Session]) -> list[Attempt]:
    with factory() as session:
        return list(session.scalars(select(Attempt).order_by(Attempt.started_at, Attempt.id)))


def incidents_of(factory: sessionmaker[Session], category: str) -> list[Incident]:
    with factory() as session:
        return list(
            session.scalars(
                select(Incident)
                .where(Incident.category == category)
                .order_by(Incident.first_observed_at)
            )
        )


def findings_of(factory: sessionmaker[Session], incident_id: UUID) -> int:
    with factory() as session:
        return len(
            list(session.scalars(select(Finding.id).where(Finding.incident_id == incident_id)))
        )
