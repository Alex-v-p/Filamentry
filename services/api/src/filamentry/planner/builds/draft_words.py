"""A change in the draft as one short sentence: "Frame is optional"."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.sentences import counted, moment
from filamentry.imports import service as imports
from filamentry.planner.builds.stored import model_names
from filamentry.planner.models import ProjectRow, RunRow
from filamentry.planner.plan_models import PlanRunRow
from filamentry.planner.schemas_draft import (
    AfterChange,
    ApprovalChange,
    CopiesChange,
    DeadlineChange,
    DraftChange,
    FilamentChange,
    FitCheckChange,
    LeftOutChange,
    NeededChange,
    OvernightChange,
    PartsChange,
    PinChange,
    PrintAgainChange,
    ProjectFirstChange,
    RemovedChange,
    SpoolChange,
)
from filamentry.spools import service as spools

_OVERNIGHT = {
    "as_rules": "follows your rules at night",
    "always": "may print at night",
    "never": "never prints at night",
}


class DraftWords:
    def __init__(self, session: Session) -> None:
        self._session = session

    def sentence(self, change: DraftChange) -> str:
        match change:
            case ProjectFirstChange(project_id=None):
                return "The planner mixes the projects"
            case ProjectFirstChange(project_id=UUID() as project_id):
                return f"{self._project(project_id)} goes first"
            case DeadlineChange():
                return self._deadline(change)
            case PartsChange():
                chosen = sum(one.is_included for one in change.parts)
                parts = counted(chosen, "part")

                return f"{self._project(change.project_id)}: {parts}, {change.sets} times"
            case PinChange() | SpoolChange() | ApprovalChange() | LeftOutChange():
                return self._about_run(change)
            case _:
                return self._about_plate(change)

    def _about_plate(self, change: DraftChange) -> str:
        plate = self._plate(getattr(change, "plate_id", None))

        match change:
            case CopiesChange():
                return f"{plate}: {counted(change.copies, 'copy', 'copies')}"
            case NeededChange():
                return f"{plate} is {'optional' if change.is_optional else 'needed'}"
            case AfterChange():
                if not change.after_plate_ids:
                    return f"{plate} can print at any place"

                return f"{plate} prints after {self._plates(change.after_plate_ids)}"
            case FitCheckChange():
                if not change.waiting_plate_ids:
                    return f"Nothing waits for the fit of {plate}"

                return f"{self._plates(change.waiting_plate_ids)} wait for the fit of {plate}"
            case OvernightChange():
                return f"{plate} {_OVERNIGHT[change.overnight]}"
            case FilamentChange():
                return self._filament(plate, change)
            case RemovedChange():
                return f"{plate} {'is removed' if change.is_removed else 'is back'}"
            case PrintAgainChange():
                again = "again" if change.times == 1 else f"{change.times} more times"

                return f"{plate} prints {again}"
            case _:
                return plate

    def _about_run(self, change: PinChange | SpoolChange | ApprovalChange | LeftOutChange) -> str:
        plate = self._plate(self._plate_of_run(change.run_id))

        match change:
            case PinChange(place=None):
                return f"{plate} isn't pinned any more"
            case PinChange():
                return f"{plate} is pinned to place {change.place}"
            case SpoolChange(spool_id=None):
                return f"The planner chooses the spool of {plate}"
            case SpoolChange(spool_id=UUID() as spool_id):
                return f"{plate} prints from {self._spool(spool_id)}"
            case ApprovalChange():
                names = [one for one in (change.colour_name, change.material) if one]
                filament = " ".join(names) or "its own filament"

                return f"{plate} {'may' if change.is_approved else 'may not'} print in {filament}"
            case LeftOutChange():
                return f"{plate} is {'left out' if change.is_left_out else 'in the plan again'}"
            case _:
                return plate

    def _filament(self, plate: str, change: FilamentChange) -> str:
        if change.always_spool_id is not None:
            return f"{plate} always prints from {self._spool(change.always_spool_id)}"

        if change.like_spool_id is not None and change.same:
            same = " and ".join(change.same)

            return f"{plate} needs the {same} of {self._spool(change.like_spool_id)}"

        return f"{plate} can print from any spool of its filament"

    def _deadline(self, change: DeadlineChange) -> str:
        project = self._project(change.project_id)

        if change.deadline_at is None:
            return f"{project} has no deadline"

        return f"{project} is done by {moment(change.deadline_at)}"

    # --- Names ---

    def _project(self, project_id: UUID) -> str:
        model_id = self._session.scalar(
            select(ProjectRow.model_id).where(ProjectRow.id == project_id)
        )
        names = {} if model_id is None else model_names(self._session, [model_id])

        return next(iter(names.values()), "A deleted model")

    def _plate(self, plate_id: UUID | None) -> str:
        if plate_id is None:
            return "A plate"

        plate = imports.plate_requirements(self._session, [plate_id]).get(plate_id)

        return "A deleted plate" if plate is None else plate.name

    def _plates(self, plate_ids: list[UUID]) -> str:
        names = [self._plate(one) for one in plate_ids]

        return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"

    def _plate_of_run(self, run_id: UUID) -> UUID | None:
        run = self._session.get(RunRow, run_id)

        if run is not None:
            return run.plate_id

        return self._session.scalar(
            select(PlanRunRow.plate_id).where(PlanRunRow.run_id == run_id).limit(1)
        )

    def _spool(self, spool_id: UUID) -> str:
        found = spools.list_stock(self._session, [spool_id])

        return found[0].label if found else "a spool that is gone"
