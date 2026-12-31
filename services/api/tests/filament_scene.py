"""The spools of D4 with the plan of the enclosure, a printer and prints on it. Holds no tests.

Every print goes the way of the real one: a row of ``printer`` that is reported to ``spools``. The
moments are those of the design, on the day before today, so that no weighing is an old one.

``python -m tests.filament_scene`` puts the same in an empty development database, to look at the
Filament page before the planner can make reservations.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.settings import get_settings
from filamentry.core.signals import Provenance, SignalState
from filamentry.printer import completion, filament_use
from filamentry.printer.contracts import (
    AttemptOrigin,
    AttemptState,
    Capability,
    CapabilitySupport,
    PrinterStatus,
)
from filamentry.printer.models import Attempt, Job, Printer
from filamentry.printer.own_slots import slots_id
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading, NewSpool, SpoolDescription
from filamentry.spools.contracts import (
    DemoSpool,
    ReservationLine,
    SlotChange,
    SlotChangeResult,
    SlotKind,
    UsageLine,
)
from filamentry.spools.free_filament_types import FreeFilament
from tests.demo_loaded import demo_counts_as_loaded


def at(clock: str) -> datetime:
    hours, minutes = (int(part) for part in clock.split(":"))
    yesterday = utc_now() - timedelta(days=1)

    return yesterday.replace(hour=hours, minute=minutes, second=0, microsecond=0)


@dataclass
class Scene:
    session: Session
    printer: Printer
    spools: dict[str, UUID] = field(default_factory=dict)
    # The planned prints, by the label of their reservation.
    runs: dict[str, UUID] = field(default_factory=dict)

    @property
    def is_demo(self) -> bool:
        return self.printer.simulated

    @property
    def slots_id(self) -> UUID:
        """Under which the slots stand: an own printer has the owner's own ones."""
        return slots_id(self.printer.id, simulated=self.is_demo)

    # --- Spools ---

    def add(
        self,
        name: str,
        net_g: str | int | None,
        tare_g: int = 200,
        *,
        material: str = "PETG",
        colour: str | None = None,
        is_sample: bool | None = None,
        rough: bool = False,
        price: str | None = None,
    ) -> UUID:
        """``is_sample`` None: of the kind of the printer."""
        reading = None

        if net_g is not None and rough:
            reading = NewReading(rough_net_g=Decimal(net_g), measured_at=at("08:00"))
        elif net_g is not None:
            reading = NewReading(
                gross_g=Decimal(net_g) + tare_g, tare_g=Decimal(tare_g), measured_at=at("08:00")
            )

        sample = self.is_demo if is_sample is None else is_sample
        described = SpoolDescription(
            name,
            material,
            colour_name=colour or name.split()[0],
            price=None if price is None else Decimal(price),
            bought_net_g=None if price is None else Decimal(1000),
        )
        self.spools[name] = spools.add_spool(
            self.session,
            OWNER,
            NewSpool(described, reading),
            demo=DemoSpool(f"{name[0]}-{len(self.spools) + 1:02}", at("08:00")) if sample else None,
        )

        return self.spools[name]

    def reserve(self, spool: str, label: str, reserved_g: str, estimate_g: str) -> UUID:
        run_id = uuid4()
        self.runs[label] = run_id
        line = ReservationLine(
            planned_run_id=run_id,
            spool_id=self.spools[spool],
            channel=1,
            reserved_g=Decimal(reserved_g),
            estimate_g=Decimal(estimate_g),
            estimate_provenance=Provenance.SLICER,
            label=label,
            simulated=self.is_demo,
        )
        spools.replace_reservations(self.session, OWNER, release_runs=[], reserve=[line])

        return run_id

    def load(
        self, channel: int | None, spool: str | None, since: str = "08:05", *, move: bool = False
    ) -> SlotChangeResult:
        """``channel`` None: the spool holder."""
        return spools.assign_slot(
            self.session,
            OWNER,
            SlotChange(
                self.slots_id,
                SlotKind.EXTERNAL if channel is None else SlotKind.FEEDER,
                channel,
                None if spool is None else self.spools[spool],
                at(since),
                move,
            ),
        )

    def amounts(self, *names: str) -> list[tuple[object, object]]:
        """What is on each spool, and what new plates can get."""
        return [(self.free(name).net_g, self.free(name).new_plates_g) for name in names]

    def free(self, spool: str) -> FreeFilament:
        spool_id = self.spools[spool]

        return spools.free_filament(self.session, [spool_id])[spool_id]

    # --- Prints ---

    def start_print(
        self,
        label: str,
        *channels: int,
        started: str = "18:01",
        seen: str = "18:16",
        run: str | None = None,
        plate_id: UUID | None = None,
    ) -> Attempt:
        """Without channels the printer doesn't say from which slots."""
        job = Job(
            printer_id=self.printer.id,
            external_id=label,
            occurrence=1,
            label=label,
            channels=list(channels) or None,
            first_seen_at=at(started),
            last_seen_at=at(seen),
            last_state=PrinterStatus.PRINTING,
        )
        self.session.add(job)
        self.session.flush()
        attempt = Attempt(
            printer_id=self.printer.id,
            observed_job_id=job.id,
            origin=AttemptOrigin.OBSERVED,
            state=AttemptState.RUNNING,
            label=label,
            simulated=self.is_demo,
            started_at=at(started),
            planned_run_id=None if run is None else self.runs[run],
            plate_id=plate_id,
            usage_lines=[],
        )
        self.session.add(attempt)
        self.tell(attempt)

        return attempt

    def end(
        self,
        attempt: Attempt,
        ended: str = "18:40",
        state: AttemptState = AttemptState.SUCCEEDED,
    ) -> Attempt:
        attempt.state = state
        attempt.ended_after = attempt.ended_by = at(ended)
        self.tell(attempt)

        return attempt

    def tell(self, attempt: Attempt) -> None:
        self.session.flush()
        filament_use.report(self.session, attempt)

    def confirm(
        self, attempt: Attempt, used: dict[str, str | None], corrects: int | None = None
    ) -> None:
        lines = tuple(
            UsageLine(self.spools[spool], None, None if grams is None else Decimal(grams), _TYPED)
            for spool, grams in used.items()
        )
        completion.confirm(
            self.session,
            OWNER,
            attempt,
            completion.Confirmation(lines=lines, corrects=corrects),
            str(uuid4()),
        )

    def report_slots(self, *slots: Mapping[str, object], seen: datetime | None = None) -> None:
        """What the printer says about its slots, ``{"channel": 1, "colour_name": "Black"}``."""
        self.printer.signals = {
            **self.printer.signals,
            "channels": signal(list(slots), seen or utc_now()),
        }
        self.session.flush()

    def report_status(self, status: PrinterStatus, seen: datetime | None = None) -> None:
        self.printer.signals = {
            **self.printer.signals,
            "status": signal(status, seen or utc_now()),
        }
        self.session.flush()


_TYPED = Provenance.MANUAL


def signal(value: object, seen: datetime) -> dict[str, object]:
    return {"value": value, "observed_at": seen.isoformat(), "reported": SignalState.FRESH}


def empty_scene(session: Session, *, is_demo: bool = False) -> Scene:
    """Only the printer: the owner's own, or the recorded demo at 18:16."""
    printer = Printer(
        key="scene",
        provider="replay" if is_demo else "cc2",
        display_name="Recorded printer" if is_demo else "Workshop printer",
        simulated=is_demo,
        has_recording_clock=is_demo,
        verified_hardware=False,
        capabilities=dict.fromkeys(Capability, CapabilitySupport.SUPPORTED),
        clock_at=at("18:16") if is_demo else None,
        clock_wall_at=utc_now() if is_demo else None,
        last_observed_at=at("18:16"),
        provider_state={},
        diagnostics=[],
        signals={},
    )
    session.add(printer)
    session.flush()

    return Scene(session, printer)


def enclosure_scene(session: Session, *, is_demo: bool = False) -> Scene:
    """Black A 192 g with 174 g reserved, Black B 158/150, Black C 176/162, White 584/565."""
    scene = empty_scene(session, is_demo=is_demo)
    scene.add("Black A", 192, 200)
    scene.add("Black B", 158, 201)
    scene.add("Black C", 176, 203)
    scene.add("White", 584, 202)
    scene.reserve("Black A", "Plate 01", "27", "21.54")
    scene.reserve("Black A", "Rear sleeve", "147", "133.14")
    scene.reserve("Black B", "Plate 06", "150", "135.23")
    scene.reserve("Black C", "Lower panel", "162", "147")
    scene.reserve("White", "White plates", "565", "520")
    scene.load(1, "Black A")
    scene.load(2, "White")
    scene.load(3, None)

    return scene


def follow(monkeypatch: pytest.MonkeyPatch, *, is_demo: bool = False) -> None:
    """Makes the printer of the scene the one that the app follows."""
    if is_demo:
        monkeypatch.setenv("FILAMENTRY_REPLAY_URL", "http://replay.internal.test:8793")
        demo_counts_as_loaded(monkeypatch)
    else:
        monkeypatch.setenv("FILAMENTRY_CC2_ENABLED", "true")

    get_settings.cache_clear()


if __name__ == "__main__":
    with unit_of_work() as database:
        enclosure_scene(database)
