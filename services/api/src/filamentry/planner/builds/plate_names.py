"""How plates are named on the pages about projects (D5, "Plate names")."""

from collections import Counter
from collections.abc import Collection, Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.imports.contracts import PlateRequirement
from filamentry.library import service as library
from filamentry.planner.builds.stored import OPEN, model_names
from filamentry.planner.models import ProjectPlateRow, ProjectRow, RunRow
from filamentry.planner.schemas_plan import PlateView


class PlateNames:
    """The plates of some projects, with a letter in front when two open projects use a number."""

    def __init__(self, session: Session, projects: Collection[ProjectRow]) -> None:
        self._project_names = model_names(session, {one.model_id for one in projects})
        self._models = {one.id: one.model_id for one in projects}
        rows = session.execute(
            select(ProjectPlateRow.project_id, ProjectPlateRow.plate_id, ProjectRow.state)
            .join(ProjectRow, ProjectRow.id == ProjectPlateRow.project_id)
            .where(
                (ProjectRow.state == OPEN) | ProjectRow.id.in_(self._models),
                ProjectPlateRow.is_removed.is_(False),
            )
        ).all()
        self.plates: dict[UUID, PlateRequirement] = imports.plate_requirements(
            session, sorted({plate_id for _, plate_id, _ in rows})
        )
        # How many open projects have a plate with this number.
        self._users = Counter(
            number
            for number, _ in {
                (self.plates[plate_id].slicer_plate_id, project_id)
                for project_id, plate_id, state in rows
                if state == OPEN and plate_id in self.plates
            }
        )
        revision_ids = {one.revision_id for plate in self.plates.values() for one in plate.contents}
        self._parts = library.revision_refs(session, sorted(revision_ids))

    def project_name(self, project_id: UUID) -> str | None:
        return self._project_names.get(self._models[project_id])

    def number(self, project_id: UUID, plate_id: UUID) -> str | None:
        plate = self.plates.get(plate_id)

        if plate is None:
            return None

        name = self.project_name(project_id)
        needs_letter = self._users[plate.slicer_plate_id] > 1 or not plate.slicer_plate_id

        return (
            f"{name[0].upper()}{plate.slicer_plate_id}"
            if needs_letter and name
            else (plate.slicer_plate_id)
        )

    def part_names(self, plate_id: UUID) -> list[str]:
        """Empty for a model with one part, which has no name of its own."""
        plate = self.plates.get(plate_id)
        refs = [] if plate is None else [self._parts.get(one.revision_id) for one in plate.contents]

        return [ref.part_name for ref in refs if ref is not None and ref.part_name is not None]

    def view(self, run: RunRow, runs: Sequence[RunRow]) -> PlateView:
        """``runs``: all planned prints of the project."""
        assert run.project_id is not None  # noqa: S101 - it is one of a project
        plate = self.plates.get(run.plate_id)
        copies = {one.copy_number for one in runs if one.plate_id == run.plate_id}

        return PlateView(
            run_id=run.id,
            plate_id=run.plate_id,
            project_id=run.project_id,
            project_name=self.project_name(run.project_id),
            model_id=None if plate is None else plate.model_id,
            number=self.number(run.project_id, run.plate_id),
            name=None if plate is None else plate.name,
            part_names=self.part_names(run.plate_id),
            copy_number=run.copy_number,
            has_copies=len(copies) > 1,
            try_number=run.try_number,
            is_demo=run.is_demo,
        )
