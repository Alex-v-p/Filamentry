"""The enclosure with its eleven parts (docs/design/D10-data.md), for the tests of projects, pieces,
the draft and fit checks. Holds no tests.

The clock, the spools and the printer are those of ``planner_scene``.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.signals import Provenance
from filamentry.demo.data import at, fixed_id
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, NewPlate, PlateContent
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewPart, NewRevision, PartKind
from filamentry.planner.builds.adding import add_projects
from filamentry.planner.builds.progress import progress_of
from filamentry.planner.models import ProjectRow, RunRow
from filamentry.planner.plan_contracts import BuildProgress, PartProgress
from filamentry.planner.schemas_builds import NewProject, OlderPiecesAnswer
from filamentry.planner.schemas_draft import PartChoice
from filamentry.printer import attempts
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState, OwnerResult
from filamentry.printer.models import Attempt
from filamentry.printer.saved_form import Confirmation, ContentResult
from filamentry.spools.contracts import UsageLine
from tests.planner_scene import BY_NUMBER, PlannerScene, open_project

# Name, purpose, how many one model needs, and the copies per plate.
PARTS: tuple[tuple[str, PartKind, int, dict[str, int]], ...] = (
    ("Frame", PartKind.NEEDED, 1, {"04": 1}),
    ("Drive rail", PartKind.NEEDED, 8, {"03": 2, "07": 2, "08": 2, "09": 2}),
    ("Rear sleeve", PartKind.NEEDED, 1, {"05": 1}),
    ("Front hood", PartKind.NEEDED, 1, {"06": 1}),
    ("Grille", PartKind.NEEDED, 1, {"06": 1}),
    ("Lower panel", PartKind.NEEDED, 1, {"10": 1}),
    ("Upper panel", PartKind.NEEDED, 1, {"11": 1}),
    ("Clip test", PartKind.TEST, 1, {"01": 1}),
    ("Sleeve test", PartKind.TEST, 1, {"01": 1}),
    ("Four-bay gauge", PartKind.TEST, 1, {"02": 1}),
    ("Nut holder", PartKind.OPTIONAL, 1, {"12": 1}),
)


@dataclass
class PartsScene:
    session: Session
    base: PlannerScene
    model_id: UUID
    parts: dict[str, UUID] = field(default_factory=dict)
    revisions: dict[str, UUID] = field(default_factory=dict)
    plates: dict[str, UUID] = field(default_factory=dict)

    # --- Projects ---

    def choices(self, *left_out: str) -> list[PartChoice]:
        """Every part but the nut holder, and without these."""
        return [
            PartChoice(part_id=part_id, is_included=name not in ("Nut holder", *left_out))
            for name, part_id in self.parts.items()
        ]

    def build(
        self,
        *left_out: str,
        sets: int = 1,
        another: bool = False,
        answers: Sequence[OlderPiecesAnswer] = (),
    ) -> UUID:
        new = NewProject(
            model_id=self.model_id,
            sets=sets,
            parts=self.choices(*left_out),
            is_another_one=another,
            printed_before=list(answers),
        )

        return add_projects(self.session, OWNER, [new]).project_ids[0]

    def project(self, project_id: UUID) -> ProjectRow:
        return self.session.get_one(ProjectRow, project_id, populate_existing=True)

    def run(self, project_id: UUID, number: str, copy: int = 1, attempt: int = 1) -> UUID:
        return self.session.scalars(
            select(RunRow.id).where(
                RunRow.project_id == project_id,
                RunRow.plate_id == self.plates[number],
                RunRow.copy_number == copy,
                RunRow.try_number == attempt,
            )
        ).one()

    def progress(self, project_id: UUID) -> BuildProgress:
        return progress_of(self.session, project_id)

    def part(self, project_id: UUID, name: str) -> PartProgress:
        found = {part.part_id: part for part in self.progress(project_id).parts}

        return found[self.parts[name]]

    # --- Prints ---

    def print_plate(
        self,
        number: str,
        project_id: UUID | None = None,
        *,
        copy: int = 1,
        good: Mapping[str, int] | None = None,
        state: AttemptState = AttemptState.SUCCEEDED,
        started: str = "2026-01-15 12:00",
        is_confirmed: bool = True,
        lines: tuple[UsageLine, ...] | None = None,
    ) -> Attempt:
        """Confirmed as good, unless ``good`` says how many pieces per part were. Without
        ``lines`` nobody knows which spool it used."""
        started_at = at(started)
        plate = imports.plate_requirements(self.session, [self.plates[number]])[self.plates[number]]
        name_of = {revision_id: name for name, revision_id in self.revisions.items()}
        contents = tuple(
            ContentResult(
                one.revision_id,
                good=(left := one.copies if good is None else good[name_of[one.revision_id]]),
                failed=one.copies - left,
            )
            for one in plate.contents
        )
        result = OwnerResult.GOOD

        if any(one.failed for one in contents):
            result = (
                OwnerResult.PARTLY_GOOD
                if any(one.good for one in contents)
                else (OwnerResult.FAILED)
            )

        form = Confirmation(result=result, contents=contents, lines=lines) if is_confirmed else None

        return attempts.log(
            self.session,
            OWNER,
            NewAttempt(
                AttemptState.FAILED if result is OwnerResult.FAILED else state,
                plate_id=self.plates[number],
                planned_run_id=None
                if project_id is None
                else self.run(project_id, number, copy=copy),
                started_at=started_at,
                ended_at=None if state is AttemptState.RUNNING else started_at + timedelta(hours=1),
                form=form,
            ),
            str(uuid4()),
        )

    def seven_plates_good(self, project_id: UUID) -> None:
        """D10, criterion 2."""
        for hour, number in enumerate(("01", "02", "10", "04", "03", "11", "05")):
            self.print_plate(number, project_id, started=f"2026-01-15 {hour + 1:02}:00")


def enclosure_with_parts(session: Session, monkeypatch: pytest.MonkeyPatch) -> PartsScene:
    """Thursday 17:40 with an idle printer, and the enclosure in the library without a project."""
    base = open_project(session, monkeypatch)
    moment = at("2026-01-14 19:20")

    with imports.recorded_as_demo(moment):
        made = library.create_model(
            session, OWNER, NewModel("Parts enclosure"), demo_id=fixed_id("parts:enclosure")
        )
        scene = PartsScene(session, base, made.model_id)
        _add_parts(scene, made.part_id)
        _add_plates(scene)

    return scene


def _add_parts(scene: PartsScene, first_part_id: UUID) -> None:
    session = scene.session

    for place, (name, kind, needed, _) in enumerate(PARTS):
        if place == 0:
            library.rename_part(session, OWNER, first_part_id, name)
            part_id = first_part_id
        else:
            part_id = library.add_part(
                session, OWNER, NewPart(scene.model_id, name, quantity=needed, kind=kind)
            )

        scene.parts[name] = part_id
        scene.revisions[name] = library.add_revision(session, OWNER, NewRevision(part_id, "1"))


def _add_plates(scene: PartsScene) -> None:
    for number, plate in BY_NUMBER.items():
        if number is None:
            continue

        contents = tuple(
            PlateContent(scene.revisions[name], copies[number])
            for name, _, _, copies in PARTS
            if number in copies
        )
        scene.plates[number] = imports.create_plate(
            scene.session,
            OWNER,
            NewPlate(
                model_id=scene.model_id,
                name=plate.name,
                contents=contents,
                channels=tuple(
                    ChannelRequirement(channel, material, colour, None, Decimal(grams or 0))
                    for channel, (material, colour, grams) in enumerate(plate.channels, start=1)
                ),
                total_grams=sum((Decimal(one or 0) for *_, one in plate.channels), Decimal(0)),
                duration_s=plate.duration_s,
                slicer_plate_id=number,
                provenance=Provenance.SLICER,
            ),
        )


def local(moment: datetime | None) -> str | None:
    return None if moment is None else f"{moment.astimezone(at('2026-01-15').tzinfo):%a %H:%M}"
