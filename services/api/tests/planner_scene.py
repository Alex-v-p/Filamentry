"""The enclosure of the design at the moments that the planner is tested with. Holds no tests.

Everything is stored the way the app does it: models, plates, spools, hours, the planning list,
reservations and prints go through the functions of their modules, on the clock of the recording.
Only two things are set directly: that clock, which the replay moves in the app, and the accepted
plan, which goes through ``planner.plan_store`` like the sample plan of the demo.

The moments, all in January 2026 (docs/design/D5.md, "The moment of each board"):

- ``open_project``: Thursday 17:40, the printer is idle and nothing is planned.
- ``accepted_plan``: Thursday 18:00, eleven plates are planned and 1,209 g is reserved.
- ``label_prints``: Thursday 18:16, the Two-tone label prints from Black A and White, without an
  estimate.
- ``saturday_evening``: Saturday 19:00 without the label: 01, 02 and 10 are printed, 04 waits to
  be confirmed and 03 prints until 20:57.
- ``plate_06_failed``: Monday 07:00 without the label: plate 06 failed and took 44 g of Black B.

The enclosure has one part here, because only a model with one part can be added to the planning
list yet. Plate 12 isn't in the project: ``PlannerScene.add_plates("12")`` adds it.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.core.signals import Provenance
from filamentry.demo.data import DemoPlate, at, fixed_id
from filamentry.demo.library_data import ENCLOSURE_PLATES
from filamentry.demo.printer_slots import fill_recorded_slots
from filamentry.demo.spool_data import SPOOLS, spool_id_of
from filamentry.imports import service as imports
from filamentry.imports.contracts import (
    ChannelRequirement,
    EstimateState,
    NewPlate,
    PlateContent,
)
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewRevision
from filamentry.planner import plan_store
from filamentry.planner import service as planner
from filamentry.planner.contracts import NewPlanItem
from filamentry.planner.engine.reserve import reserve_grams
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
from filamentry.printer import attempts
from filamentry.printer import service as printer
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState, OwnerResult
from filamentry.printer.models import Attempt, Printer
from filamentry.printer.saved_form import Confirmation
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading, NewSpool, SpoolDescription
from filamentry.spools.contracts import DemoSpool, ReservationLine, UsageLine
from tests.filament_scene import follow

BY_NUMBER = {plate.number: plate for plate in ENCLOSURE_PLATES}

# The accepted plan: order, spool, slot, and the spool that has to come out of it.
PLANNED = (
    ("01", "Black A", 1, None),
    ("02", "White", 2, None),
    ("10", "Black C", 3, None),
    ("04", "White", 2, None),
    ("03", "White", 2, None),
    ("11", "Black D", 4, None),
    ("05", "Black A", 1, None),
    ("07", "White", 2, None),
    ("08", "White", 2, None),
    ("06", "Black B", 3, "Black C"),
    ("09", "White", 2, None),
)
MAIN_PLATES = tuple(sorted(number for number, *_ in PLANNED))
_PLANNED_SPOOL = {number: spool for number, spool, *_ in PLANNED}

# When the plates really started: Test clip, outside the plan, printed first until 19:30.
STARTED = {
    "01": "2026-01-15 19:45",
    "02": "2026-01-15 22:09",
    "10": "2026-01-16 07:15",
    "04": "2026-01-16 21:28",
    "03": "2026-01-17 18:23",
    "11": "2026-01-17 21:12",
    "05": "2026-01-18 09:43",
    "07": "2026-01-18 17:15",
    "08": "2026-01-18 20:04",
    "06": "2026-01-18 22:53",
    "09": "2026-01-19 07:15",
}


@dataclass
class PlannerScene:
    session: Session
    printer: Printer
    model_id: UUID
    label_revision_id: UUID
    # By the number of the plate, and by the name of the spool.
    plates: dict[str, UUID]
    spools: dict[str, UUID]
    # The first copy of each plate on the planning list.
    runs: dict[str, UUID] = field(default_factory=dict)
    project_id: UUID | None = None
    plan_id: UUID | None = None

    def set_clock(self, local: str) -> None:
        """Moves the recording, such as to "2026-01-15 18:16"."""
        _set_clock(self.printer, local)
        self.session.flush()

    def amounts(self, spool: str) -> tuple[Decimal | None, Decimal, Decimal | None]:
        """What is on the spool, what is reserved there, and what new plates get."""
        spool_id = self.spools[spool]
        free = spools.free_filament(self.session, [spool_id])[spool_id]

        return free.net_g, free.reserved_g, free.new_plates_g

    def enter_figures(self, number: str, grams: str) -> None:
        """The owner types other grams for a plate with one colour. They are current at once."""
        [(material, colour, _)] = BY_NUMBER[number].channels
        imports.set_manual_estimate(
            self.session,
            OWNER,
            self.plates[number],
            channels=[ChannelRequirement(1, material, colour, None, Decimal(grams))],
            total_grams=Decimal(grams),
            duration_s=BY_NUMBER[number].duration_s,
        )

    # --- Planning ---

    def add_plates(self, *numbers: str) -> None:
        """Adds these plates to the planning list, each once."""
        added = planner.add_item(
            self.session,
            OWNER,
            NewPlanItem(self.model_id, tuple(self.plates[number] for number in numbers)),
        )
        self.project_id = added.project_id
        self.runs |= dict(zip(numbers, added.run_ids, strict=True))

    def accept(self) -> UUID:
        """The plan of the design, with its reservations, on the times that follow from now."""
        now = printer.source_state(self.session).now
        plan_store.lock_planner(self.session)
        self.plan_id = plan_store.store_proposal(self.session, self.new_plan(), now)
        spools.replace_reservations(
            self.session, OWNER, release_runs=[], reserve=[self._line(one) for one in MAIN_PLATES]
        )
        plan_store.mark_accepted(self.session, self.plan_id, now)

        return self.plan_id

    def new_plan(self) -> NewPlan:
        plates = [BY_NUMBER[number] for number, *_ in PLANNED]
        durations = [plate.duration_s or 0 for plate in plates]
        found = planner.first_moment(self.session, durations, copies=1)
        assert found.limited is None
        settings = planner.get_preferences(self.session)
        figures = imports.plate_requirements(self.session, list(self.plates.values()))
        runs = tuple(
            PlanRun(
                run_id=self.runs[number],
                plate_id=self.plates[number],
                project_id=self.project_id,
                copy_number=1,
                try_number=1,
                is_demo=True,
                place=place,
                starts_at=times.start_at,
                ends_at=times.ends_at,
                off_bed_at=times.take_off_at,
                estimate_id=figures[self.plates[number]].estimate_id,
                estimate_state=EstimateState.CURRENT,
                duration_s=BY_NUMBER[number].duration_s,
                lines=(
                    PlanLine(
                        channel=1,
                        spool_id=self.spools[spool],
                        slot=slot,
                        takes_out_spool_id=None if out is None else self.spools[out],
                        estimate_g=grams_of(number),
                        reserved_g=reserve_of(number),
                    ),
                ),
            )
            for place, ((number, spool, slot, out), times) in enumerate(
                zip(PLANNED, found.prints, strict=True), start=1
            )
        )

        return NewPlan(
            causes=(Cause(CauseCode.FIRST_PLAN),),
            basis=PlanBasis("the basis of the scene", {}),
            # The sample plan was made with that wish off, and the setting itself is on.
            made_with=PlanMadeWith(settings.version, replace(settings, avoid_leftovers=False)),
            totals=PlanTotals(
                plates_planned=len(runs),
                plates_total=len(runs),
                reserved_g=sum((reserve_of(number) for number in MAIN_PLATES), Decimal(0)),
                print_s=sum(durations),
                swap_s=len(runs) * settings.swap_time_s,
                last_print_ends_at=runs[-1].ends_at,
                off_bed_at=runs[-1].off_bed_at,
            ),
            runs=runs,
            is_proven=True,
            is_demo=True,
            draft_version=0,
        )

    def _line(self, number: str) -> ReservationLine:
        return ReservationLine(
            planned_run_id=self.runs[number],
            spool_id=self.spools[_PLANNED_SPOOL[number]],
            channel=1,
            reserved_g=reserve_of(number),
            estimate_g=grams_of(number),
            estimate_provenance=Provenance.SLICER,
            label=f"Plate {number} · {BY_NUMBER[number].name}",
            simulated=True,
        )

    # --- Prints ---

    def start(self, number: str, *, spool: str | None = None) -> Attempt:
        """The plate prints since its real start. ``spool`` None: the planned one."""
        lines = (_used(self.spools[spool or _PLANNED_SPOOL[number]], None),)

        return self._log(number, AttemptState.RUNNING, form=Confirmation(lines=lines))

    def end(self, number: str) -> Attempt:
        """It printed, and waits to be confirmed."""
        return self._log(number, AttemptState.SUCCEEDED)

    def finish(
        self, number: str, *, result: OwnerResult = OwnerResult.GOOD, used_g: str | None = None
    ) -> Attempt:
        """It printed and is confirmed. ``used_g`` None: its estimate."""
        grams = grams_of(number) if used_g is None else Decimal(used_g)
        is_good = result is OwnerResult.GOOD

        return self._log(
            number,
            AttemptState.SUCCEEDED if is_good else AttemptState.FAILED,
            form=Confirmation(
                result=result, lines=(_used(self.spools[_PLANNED_SPOOL[number]], grams),)
            ),
        )

    def start_label(self) -> Attempt:
        """A print outside the plan that takes Black A and White, and nobody knows how much."""
        lines = (
            _used(self.spools["Black A"], None, channel=1),
            _used(self.spools["White"], None, channel=2),
        )

        return attempts.log(
            self.session,
            OWNER,
            NewAttempt(
                AttemptState.RUNNING,
                revision_id=self.label_revision_id,
                started_at=at("2026-01-15 18:01"),
                form=Confirmation(lines=lines),
            ),
            str(uuid4()),
        )

    def _log(self, number: str, state: AttemptState, form: Confirmation | None = None) -> Attempt:
        started_at = at(STARTED[number])
        ended_at = started_at + timedelta(seconds=BY_NUMBER[number].duration_s or 0)

        return attempts.log(
            self.session,
            OWNER,
            NewAttempt(
                state,
                plate_id=self.plates[number],
                planned_run_id=self.runs[number],
                started_at=started_at,
                ended_at=None if state is AttemptState.RUNNING else ended_at,
                form=form,
            ),
            str(uuid4()),
        )


def _set_clock(recorded: Printer, local: str) -> None:
    """As a look of the worker leaves it."""
    recorded.clock_at = recorded.last_observed_at = at(local)
    recorded.clock_wall_at = utc_now()


def _used(spool_id: UUID, grams: Decimal | None, channel: int = 1) -> UsageLine:
    return UsageLine(spool_id, channel, grams, Provenance.MANUAL)


def grams_of(number: str) -> Decimal:
    [(_, _, grams)] = BY_NUMBER[number].channels
    assert grams is not None

    return Decimal(grams)


def reserve_of(number: str) -> Decimal:
    reserve = reserve_grams(grams_of(number))
    assert reserve is not None

    return reserve


# --- The moments ----------------------------------------------------------------------------------


def open_project(
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    *,
    net_g: Mapping[str, Sequence[str]] | None = None,
) -> PlannerScene:
    """``net_g`` replaces a spool of the design by others, such as White by two of 292 g:
    ``{"White": ("292", "292")}``. They are called "White 1" and "White 2"."""
    follow(monkeypatch, is_demo=True)
    printer_id = printer.ensure_recorded_printer(session)
    assert printer_id is not None
    followed = session.get_one(Printer, printer_id)
    _set_clock(followed, "2026-01-15 17:40")
    session.flush()

    planner.load_sample_hours(session)
    kept = _add_spools(session, net_g or {})

    if net_g is None:
        fill_recorded_slots(session)

    model_id, plates = _add_enclosure(session)
    _, label_revision_id = _add_model(session, "Two-tone label")
    scene = PlannerScene(session, followed, model_id, label_revision_id, plates, kept)
    scene.add_plates(*MAIN_PLATES)

    return scene


def accepted_plan(session: Session, monkeypatch: pytest.MonkeyPatch) -> PlannerScene:
    scene = open_project(session, monkeypatch)
    scene.set_clock("2026-01-15 18:00")
    scene.accept()

    return scene


def label_prints(session: Session, monkeypatch: pytest.MonkeyPatch) -> PlannerScene:
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-15 18:16")
    scene.start_label()

    return scene


def saturday_evening(session: Session, monkeypatch: pytest.MonkeyPatch) -> PlannerScene:
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-17 19:00")

    for number in ("01", "02", "10"):
        scene.finish(number)

    scene.end("04")
    scene.start("03")

    return scene


def plate_06_failed(session: Session, monkeypatch: pytest.MonkeyPatch) -> PlannerScene:
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-19 07:00")

    for number in ("01", "02", "10", "04", "03", "11", "05", "07", "08"):
        scene.finish(number)

    scene.finish("06", result=OwnerResult.FAILED, used_g="44")

    return scene


# --- What is there --------------------------------------------------------------------------------


def _add_spools(session: Session, net_g: Mapping[str, Sequence[str]]) -> dict[str, UUID]:
    added: dict[str, UUID] = {}

    for spool in SPOOLS:
        # Only those that were weighed: the others are never planned.
        if spool.gross_g is None or spool.tare_g is None:
            continue

        amounts = net_g.get(spool.label)
        weights = (
            {spool.label: spool.gross_g}
            if amounts is None
            else {
                f"{spool.label} {number}": Decimal(net) + spool.tare_g
                for number, net in enumerate(amounts, start=1)
            }
        )

        for label, gross_g in weights.items():
            code = spool.code if label == spool.label else f"{spool.code}{label[-1]}"
            moment = at(spool.added)
            added[label] = spools.add_spool(
                session,
                OWNER,
                NewSpool(
                    SpoolDescription(label, spool.material, colour_name=spool.colour),
                    NewReading(gross_g=gross_g, tare_g=spool.tare_g, measured_at=moment),
                ),
                demo=DemoSpool(
                    code=code,
                    added_at=moment,
                    # The slots of the recording find their spool by it.
                    spool_id=spool_id_of(spool) if label == spool.label else None,
                ),
            )

    return added


def _add_model(session: Session, name: str) -> tuple[UUID, UUID]:
    """A sample model with one part, and the revision of that."""
    with imports.recorded_as_demo(at("2026-01-14 19:20")):
        made = library.create_model(
            session, OWNER, NewModel(name), demo_id=fixed_id(f"scene:{name}")
        )

        return made.model_id, library.add_revision(session, OWNER, NewRevision(made.part_id, "1"))


def _add_enclosure(session: Session) -> tuple[UUID, dict[str, UUID]]:
    model_id, revision_id = _add_model(session, "NAS enclosure")

    with imports.recorded_as_demo(at("2026-01-14 19:20")):
        plates = {
            number: imports.create_plate(session, OWNER, _new_plate(model_id, revision_id, plate))
            for number, plate in BY_NUMBER.items()
            if number is not None
        }

    return model_id, plates


def _new_plate(model_id: UUID, revision_id: UUID, plate: DemoPlate) -> NewPlate:
    channels = tuple(
        ChannelRequirement(channel, material, colour, None, Decimal(grams or 0))
        for channel, (material, colour, grams) in enumerate(plate.channels, start=1)
    )

    return NewPlate(
        model_id=model_id,
        name=plate.name,
        contents=(PlateContent(revision_id, 1),),
        channels=channels,
        total_grams=sum((Decimal(grams or 0) for *_, grams in plate.channels), Decimal(0)),
        duration_s=plate.duration_s,
        slicer_plate_id=plate.number,
        provenance=Provenance.SLICER,
    )


def times_of(moment: datetime | None) -> str | None:
    """A moment on the wall clock, such as "Mon 09:49"."""
    return None if moment is None else f"{moment.astimezone(at('2026-01-15').tzinfo):%a %H:%M}"
