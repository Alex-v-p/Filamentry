"""How plates and spools of a plan are named, with everything read once."""

from collections import Counter, defaultdict
from collections.abc import Collection, Iterable
from functools import cached_property
from uuid import UUID

from sqlalchemy import func, select

from filamentry.library import service as library
from filamentry.library.contracts import RevisionRef
from filamentry.planner.follow.facts import PlanNow
from filamentry.planner.models import RunRow
from filamentry.planner.plan_contracts import PlanRun
from filamentry.planner.schemas_plan import PlateView, SpoolInPlan
from filamentry.spools import service as spools
from filamentry.spools.contracts import SpoolStock


class Names:
    def __init__(self, now: PlanNow) -> None:
        self._now = now
        self._runs = {run.run_id: run for run in now.plan.runs}
        self._stock: dict[UUID, SpoolStock] = {}

    # --- Plates ---

    def plate(self, run_id: UUID) -> PlateView:
        run = self._runs[run_id]
        plate = self._now.plates.get(run.plate_id)

        return PlateView(
            run_id=run.run_id,
            plate_id=run.plate_id,
            project_id=run.project_id,
            project_name=self.project(run.project_id),
            model_id=None if plate is None else plate.model_id,
            number=self._number(run),
            name=None if plate is None else plate.name,
            part_names=self._parts(run),
            copy_number=run.copy_number,
            has_copies=self._copies[run.project_id, run.plate_id] > 1,
            try_number=run.try_number,
            is_demo=run.is_demo,
        )

    def plate_if_planned(self, run_id: UUID | None) -> PlateView | None:
        return None if run_id is None or run_id not in self._runs else self.plate(run_id)

    def plates(self, run_ids: Iterable[UUID]) -> list[PlateView]:
        return [self.plate(run_id) for run_id in run_ids]

    def name(self, run_id: UUID) -> str:
        """In a sentence. A plate that is gone has no name of its own any more."""
        found = self.plate(run_id)

        return found.name or found.number or "This plate"

    def project(self, project_id: UUID | None) -> str | None:
        return None if project_id is None else self._projects.get(project_id)

    @cached_property
    def _projects(self) -> dict[UUID, str]:
        """A project is called after its model."""
        rows = self._now.projects
        models = library.model_summaries(
            self._now.session, sorted({row.model_id for row in rows.values()})
        )
        names = {model.id: model.name for model in models}

        return {
            project_id: names[row.model_id]
            for project_id, row in rows.items()
            if row.model_id in names
        }

    @cached_property
    def _copies(self) -> Counter[tuple[UUID | None, UUID]]:
        found = self._now.session.execute(
            select(RunRow.project_id, RunRow.plate_id, func.max(RunRow.copy_number))
            .where(RunRow.project_id.in_(list(self._now.projects)))
            .group_by(RunRow.project_id, RunRow.plate_id)
        )

        return Counter({(project_id, plate_id): most for project_id, plate_id, most in found})

    def _number(self, run: PlanRun) -> str | None:
        plate = self._now.plates.get(run.plate_id)

        if plate is None:
            return None

        letter = self._letters.get((run.project_id, plate.slicer_plate_id), "")

        return f"{letter}{plate.slicer_plate_id}"

    @cached_property
    def _letters(self) -> dict[tuple[UUID | None, str], str]:
        """The first letter of a project stands before a number that an older project has too."""
        projects = self._now.projects
        owners: defaultdict[str, set[UUID]] = defaultdict(set)

        for run in self._runs.values():
            plate = self._now.plates.get(run.plate_id)

            if plate is not None and run.project_id in projects:
                owners[plate.slicer_plate_id].add(run.project_id)

        letters: dict[tuple[UUID | None, str], str] = {}

        for number, project_ids in owners.items():
            _, *newer = sorted(project_ids, key=lambda one: (projects[one].created_at, one))

            for project_id in newer:
                letters[project_id, number] = (self.project(project_id) or "")[:1].upper()

        return letters

    def _parts(self, run: PlanRun) -> list[str]:
        plate = self._now.plates.get(run.plate_id)
        found = []

        for content in () if plate is None else plate.contents:
            revision = self._revisions.get(content.revision_id)

            if revision is not None:
                found.append(revision.part_name or revision.model_name)

        return found

    @cached_property
    def _revisions(self) -> dict[UUID, RevisionRef]:
        wanted = {
            content.revision_id for plate in self._now.plates.values() for content in plate.contents
        }

        return library.revision_refs(self._now.session, sorted(wanted))

    # --- Spools ---

    def spool(self, spool_id: UUID) -> SpoolInPlan:
        stock = self.stock(spool_id)

        return SpoolInPlan(
            spool_id=spool_id, label=stock.label, code=stock.code, colour_hex=stock.colour_hex
        )

    def stock(self, spool_id: UUID) -> SpoolStock:
        if spool_id not in self._stock:
            self._read_spools([spool_id, *self._planned_spools])

        return self._stock[spool_id]

    def _read_spools(self, spool_ids: Collection[UUID]) -> None:
        missing = sorted({one for one in spool_ids if one not in self._stock})
        found = spools.list_stock(self._now.session, missing)
        self._stock |= {stock.spool_id: stock for stock in found}

    @cached_property
    def _planned_spools(self) -> set[UUID]:
        return {
            line.spool_id
            for run in self._runs.values()
            for line in run.lines
            if line.spool_id is not None
        }
