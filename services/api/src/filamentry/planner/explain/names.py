"""The names of plates, projects and spools, read once for one or more plans."""

from collections import defaultdict
from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.library import service as library
from filamentry.planner.models import ProjectRow
from filamentry.planner.plan_contracts import NewPlan, PlanRun
from filamentry.planner.schemas_plan import PlateView, SpoolInPlan
from filamentry.spools import service as spools

_NOT_THERE = "A deleted plate"


class PlanNames:
    def __init__(self, session: Session, *plans: NewPlan | None) -> None:
        self._runs = {run.run_id: run for plan in plans if plan is not None for run in plan.runs}
        runs = self._runs.values()
        self.plates = imports.plate_requirements(session, sorted({run.plate_id for run in runs}))
        rows = session.scalars(
            select(ProjectRow).where(
                ProjectRow.id.in_({run.project_id for run in runs if run.project_id is not None})
            )
        ).all()
        self.models_of_projects = {row.id: row.model_id for row in rows}
        models = {
            model.id: model.name
            for model in library.model_summaries(session, sorted({row.model_id for row in rows}))
        }
        self.projects = {row.id: models.get(row.model_id) for row in rows}
        self._parts = library.revision_refs(
            session,
            sorted({one.revision_id for plate in self.plates.values() for one in plate.contents}),
        )
        spool_ids = {
            spool_id
            for run in runs
            for line in run.lines
            for spool_id in (line.spool_id, line.takes_out_spool_id)
            if spool_id is not None
        }
        spool_ids |= {
            run.left_out.spool_id
            for run in runs
            if run.left_out is not None and run.left_out.spool_id is not None
        }
        self.stock = {one.spool_id: one for one in spools.list_stock(session)}
        gone = sorted(spool_ids - self.stock.keys())

        if gone:
            self.stock |= {one.spool_id: one for one in spools.list_stock(session, gone)}

        self._copies: defaultdict[tuple[UUID | None, UUID], set[int]] = defaultdict(set)
        projects_with: defaultdict[str, set[UUID | None]] = defaultdict(set)

        for run in runs:
            self._copies[run.project_id, run.plate_id].add(run.copy_number)

            if run.plate_id in self.plates:
                projects_with[self.plates[run.plate_id].slicer_plate_id].add(run.project_id)

        # The first letter of the project stands in front when two use the same number (D5).
        self._shared_numbers = {number for number, ids in projects_with.items() if len(ids) > 1}

    def run(self, run_id: UUID) -> PlanRun | None:
        return self._runs.get(run_id)

    def plate(self, run: PlanRun) -> PlateView:
        plate = self.plates.get(run.plate_id)
        project_name = None if run.project_id is None else self.projects.get(run.project_id)
        number = None if plate is None else plate.slicer_plate_id

        if number in self._shared_numbers and project_name:
            number = f"{project_name[0].upper()}{number}"

        part_names = [
            name
            for content in (() if plate is None else plate.contents)
            if content.revision_id in self._parts
            and (name := self._parts[content.revision_id].part_name) is not None
        ]

        return PlateView(
            run_id=run.run_id,
            plate_id=run.plate_id,
            project_id=run.project_id,
            project_name=project_name,
            model_id=None if plate is None else plate.model_id,
            number=number,
            name=None if plate is None else plate.name,
            part_names=part_names,
            copy_number=run.copy_number,
            has_copies=len(self._copies[run.project_id, run.plate_id]) > 1,
            try_number=run.try_number,
            is_demo=run.is_demo,
        )

    def plate_of(self, run_id: UUID | None) -> PlateView | None:
        run = None if run_id is None else self._runs.get(run_id)

        return None if run is None else self.plate(run)

    def text(self, run: PlanRun) -> str:
        """The plate in running text: "Frame", or "Rail pair, copy 2"."""
        view = self.plate(run)
        name = view.name or _NOT_THERE

        return f"{name}, copy {run.copy_number}" if view.has_copies else name

    def spool(self, spool_id: UUID | None) -> SpoolInPlan | None:
        stock = None if spool_id is None else self.stock.get(spool_id)

        if stock is None:
            return None

        return SpoolInPlan(
            spool_id=stock.spool_id,
            label=stock.label,
            code=stock.code,
            colour_hex=stock.colour_hex,
        )

    def spools(self, run: PlanRun) -> list[SpoolInPlan]:
        found = [self.spool(line.spool_id) for line in run.lines]

        return [spool for spool in found if spool is not None]


def joined(names: Iterable[str]) -> str:
    """ "01", "01 and 02", "01, 02 and 03"."""
    *others, last = names

    return f"{', '.join(others)} and {last}" if others else last
