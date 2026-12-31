"""Whether a change can be in the draft, still says something, and differs from what is stored."""

from functools import cached_property
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.imports import service as imports
from filamentry.imports.contracts import PlateRequirement
from filamentry.planner import plan_store, preferences
from filamentry.planner.builds import part_choice
from filamentry.planner.builds.adding import plate_rows, stored_filament
from filamentry.planner.builds.applying import rule_of, spools_with
from filamentry.planner.builds.draft_rows import READ, project_of_run
from filamentry.planner.builds.links import Links
from filamentry.planner.builds.part_choice import ChosenPlates, part_rows
from filamentry.planner.builds.runs import runs_of, started_copies, started_runs
from filamentry.planner.builds.stored import find_project, require_open
from filamentry.planner.models import ProjectPlateRow, RunRow
from filamentry.planner.plan_contracts import StoredPlan
from filamentry.planner.plan_models import ApprovalRow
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
from filamentry.spools.contracts import SpoolStock

_DAY_S = 24 * 60 * 60


class DraftChecks:
    """Reads each project, plate and print once per request."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._plates: dict[UUID, dict[UUID, ProjectPlateRow]] = {}
        self._links: dict[UUID, Links] = {}
        self._is_started: dict[tuple[UUID, UUID], bool] = {}

    # --- What there is ---

    @cached_property
    def accepted(self) -> StoredPlan | None:
        return plan_store.accepted_plan(self._session)

    @cached_property
    def _pins(self) -> dict[UUID, int | None]:
        """Of the accepted plan: they go on until the draft says something else."""
        stored = {} if self.accepted is None else self.accepted.draft
        changes = [READ.validate_python(value) for value in stored.values()]

        return {one.run_id: one.place for one in changes if isinstance(one, PinChange)}

    def plates(self, project_id: UUID) -> dict[UUID, ProjectPlateRow]:
        if project_id not in self._plates:
            self._plates[project_id] = {
                row.plate_id: row for row in plate_rows(self._session, project_id)
            }

        return self._plates[project_id]

    def links(self, project_id: UUID) -> Links:
        """As stored, without the draft."""
        if project_id not in self._links:
            self._links[project_id] = Links.read(self._session, project_id)

        return self._links[project_id]

    def is_started(self, project_id: UUID, plate_id: UUID) -> bool:
        """Every copy that is wanted has a print, so nothing about how it prints can change."""
        key = (project_id, plate_id)

        if key not in self._is_started:
            row = self.plates(project_id).get(plate_id)
            runs = runs_of(self._session, project_id, plate_id)
            started = started_runs(self._session, [run.id for run in runs])
            open_runs = [run for run in runs if run.id not in started]
            self._is_started[key] = row is not None and bool(started) and not open_runs

        return self._is_started[key]

    # --- Dropped without a message ---

    def is_dropped(self, change: DraftChange) -> bool:
        """It is about a plate that started meanwhile (D5, "There is one draft")."""
        match change:
            case PinChange() | SpoolChange() | ApprovalChange() | LeftOutChange():
                return bool(started_runs(self._session, [change.run_id]))
            case (
                NeededChange()
                | AfterChange()
                | FitCheckChange()
                | OvernightChange()
                | FilamentChange()
                | RemovedChange()
            ):
                return self.is_started(change.project_id, change.plate_id)
            case _:
                return False

    # --- Refused ---

    def check(self, change: DraftChange, now: Links) -> None:
        """``now``: the links with this change in them."""
        self._check_target(change)

        match change:
            case CopiesChange():
                self._check_copies(change)
            case RemovedChange(is_removed=True):
                self._check_only_plate(change)
            case OvernightChange(overnight="never"):
                self._check_never(change)
            case AfterChange() | FitCheckChange():
                self._check_order(change, now)
            case SpoolChange():
                self._check_spool(change)
            case FilamentChange():
                self._check_rule(change)
            case ApprovalChange(is_approved=True):
                self._check_approval(change)
            case PartsChange():
                self._check_parts(change)
            case _:
                pass

    def _check_target(self, change: DraftChange) -> None:
        if isinstance(change, PinChange | SpoolChange | ApprovalChange | LeftOutChange):
            project_id = project_of_run(self._session, change.run_id)

            if project_id is None and self._session.get(RunRow, change.run_id) is None:
                raise NotFoundError("This print isn't on your list any more.")
        else:
            project_id = change.project_id

        if project_id is not None:
            require_open(find_project(self._session, project_id))

        plate_id = getattr(change, "plate_id", None)

        if plate_id is None or project_id is None:
            return

        if plate_id not in self.plates(project_id):
            raise NotFoundError("This plate isn't in the project any more.")

    def _check_copies(self, change: CopiesChange) -> None:
        started = started_copies(self._session, change.project_id, change.plate_id)

        if change.copies < started:
            verb = "is" if started == 1 else "are"
            raise InvalidInputError(
                f"Enter {started} or more, {started} {verb} already printed.",
                code="already_printed",
                context={"fewest_copies": started},
            )

    def _check_only_plate(self, change: RemovedChange) -> None:
        others = [
            row
            for row in self.plates(change.project_id).values()
            if row.plate_id != change.plate_id and not row.is_removed
        ]

        if not others:
            raise ConflictError(
                "This is the only plate. Stop the project instead.", code="only_plate"
            )

    def never_overnight_is_possible(self, duration_s: int | None) -> bool:
        """Longer than the time between two nights less one swap can never fit. An unknown time
        could, so that isn't refused."""
        return duration_s is None or duration_s <= self._between_two_nights_s

    @cached_property
    def _between_two_nights_s(self) -> int:
        settings = preferences.get_preferences(self._session)
        sleep = settings.sleep_hours
        asleep_s = (_seconds(sleep.end) - _seconds(sleep.start)) % _DAY_S

        return _DAY_S - asleep_s - settings.swap_time_s

    def _check_never(self, change: OvernightChange) -> None:
        plate = self._requirement(change.plate_id)

        if plate is not None and not self.never_overnight_is_possible(plate.duration_s):
            raise ConflictError(
                "This plate prints longer than fits between two nights.",
                code="too_long_for_a_day",
                context={
                    "duration_s": plate.duration_s,
                    "available_s": self._between_two_nights_s,
                },
            )

    def _check_order(self, change: AfterChange | FitCheckChange, now: Links) -> None:
        named = (
            change.after_plate_ids if isinstance(change, AfterChange) else change.waiting_plate_ids
        )
        known = {
            row.plate_id for row in self.plates(change.project_id).values() if not row.is_removed
        }

        if not set(named) <= known:
            raise NotFoundError("One of these plates isn't in the project any more.")

        if now.has_circle:
            raise ConflictError(
                "These plates would wait for each other.", code="waits_for_each_other"
            )

    def _check_spool(self, change: SpoolChange) -> None:
        if change.spool_id is not None:
            self._check_usable(change.spool_id)

    def _check_rule(self, change: FilamentChange) -> None:
        if change.always_spool_id is not None:
            self._check_usable(change.always_spool_id)

        if change.like_spool_id is None:
            if change.same:
                raise InvalidInputError("Choose the spool it has to be like.")

            return

        spool = self._spool(change.like_spool_id)

        if any(getattr(spool, name) is None for name in change.same):
            raise InvalidInputError(
                f"Not everything about {spool.label} is known, so nothing can be the same.",
                code="value_unknown",
            )

    def _check_usable(self, spool_id: UUID) -> None:
        spool = self._spool(spool_id)

        if spool.retired:
            raise ConflictError(f"{spool.label} is used up.", code="spool_used_up")

    def _spool(self, spool_id: UUID) -> SpoolStock:
        found = spools.list_stock(self._session, [spool_id])

        if not found:
            raise ConflictError("This spool isn't there any more.", code="spool_gone")

        return found[0]

    def _check_approval(self, change: ApprovalChange) -> None:
        """ "Another colour": figures for it, typed or from a file. "Another material": only from a
        file that was sliced for it (D10, "Colours")."""
        if change.material is None and change.colour_name is None:
            raise InvalidInputError("Say which filament it is.")

        if change.estimate_id is None:
            return

        run = self._session.get(RunRow, change.run_id)
        plate_id = None if run is None else run.plate_id
        plate = None if plate_id is None else self._requirement(plate_id)

        if plate is None:
            return

        sets = imports.figure_sets(self._session, [plate.plate_id]).get(plate.plate_id, [])
        chosen = next((one for one in sets if one.summary.estimate_id == change.estimate_id), None)

        if chosen is None:
            raise ConflictError("These figures are of another plate.", code="no_estimate")

        own = next((one for one in plate.channels if one.channel == change.channel), None)
        is_other_material = (
            own is not None
            and own.material is not None
            and change.material is not None
            and own.material.casefold() != change.material.casefold()
        )

        if is_other_material and chosen.summary.origin == "typed":
            raise ConflictError(
                "Another material needs a file that was sliced for it.", code="needs_new_slice"
            )

    def _check_parts(self, change: PartsChange) -> None:
        project = find_project(self._session, change.project_id)
        unanswered = part_choice.parts_without_choice(self._session, project)
        known = {part.part_id for part in part_rows(self._session, project.id)}
        known |= {part.part_id for part in unanswered}

        if len(known) < 2:
            raise InvalidInputError("This model has only one part.")

        if not {one.part_id for one in change.parts} <= known:
            raise ConflictError(
                "The parts of this model changed. Choose them again.", code="part_gone"
            )

        if not any(one.is_included for one in change.parts):
            raise InvalidInputError("Choose at least one part.", code="no_part")

    def _requirement(self, plate_id: UUID) -> PlateRequirement | None:
        return imports.plate_requirements(self._session, [plate_id]).get(plate_id)

    # --- Nothing changed ---

    def is_as_stored(self, change: DraftChange) -> bool:
        """The same as in the project or the accepted plan, so it is no change."""
        match change:
            case PinChange():
                return self._pins.get(change.run_id) == change.place
            case ProjectFirstChange():
                first = None if self.accepted is None else self.accepted.first_project_id

                return first == change.project_id
            case SpoolChange() | ApprovalChange() | LeftOutChange():
                return self._is_run_as_stored(change)
            case DeadlineChange():
                return self._is_deadline_as_stored(change)
            case PartsChange():
                return self._are_parts_as_stored(change)
            case PrintAgainChange():
                return change.times == 0
            case AfterChange():
                after = self.links(change.project_id).after(change.plate_id)

                return after == set(change.after_plate_ids)
            case FitCheckChange():
                waiting = self.links(change.project_id).waiting_for(change.plate_id)

                return waiting == set(change.waiting_plate_ids)
            case _:
                return self._is_plate_as_stored(change)

    def _is_plate_as_stored(self, change: DraftChange) -> bool:
        if not isinstance(
            change, CopiesChange | NeededChange | OvernightChange | RemovedChange | FilamentChange
        ):
            return False

        row = self.plates(change.project_id)[change.plate_id]

        match change:
            case CopiesChange():
                return row.copies == change.copies and not row.is_removed
            case NeededChange():
                return row.is_optional == change.is_optional
            case OvernightChange():
                return row.overnight == change.overnight
            case RemovedChange():
                return row.is_removed == change.is_removed
            case FilamentChange():
                stored = {rule["channel"]: rule for rule in row.filament_rules or ()}

                return stored.get(change.channel) == rule_of(change)

    def _is_run_as_stored(self, change: SpoolChange | ApprovalChange | LeftOutChange) -> bool:
        run = self._session.get(RunRow, change.run_id, populate_existing=True)

        match change:
            case LeftOutChange():
                return (run is not None and run.is_left_out) == change.is_left_out
            case SpoolChange():
                chosen = [] if run is None else run.chosen_spools

                return spools_with(chosen, change) == chosen
            case ApprovalChange():
                return self._is_approval_as_stored(change)

    def _is_approval_as_stored(self, change: ApprovalChange) -> bool:
        row = self._session.scalars(
            select(ApprovalRow).where(
                ApprovalRow.run_id == change.run_id, ApprovalRow.channel == change.channel
            )
        ).one_or_none()

        if row is None or not change.is_approved:
            return row is None and not change.is_approved

        return (row.material, row.colour_name, row.estimate_id) == (
            change.material,
            change.colour_name,
            change.estimate_id,
        )

    def _is_deadline_as_stored(self, change: DeadlineChange) -> bool:
        project = find_project(self._session, change.project_id)

        if change.deadline_at is None:
            return project.deadline_at is None

        return (project.deadline_at, project.when_late) == (change.deadline_at, change.when_late)

    def _are_parts_as_stored(self, change: PartsChange) -> bool:
        if find_project(self._session, change.project_id).sets != change.sets:
            return False

        rows = {part.part_id: part for part in part_rows(self._session, change.project_id)}

        for one in change.parts:
            row = rows.get(one.part_id)

            # The first answer about this part, so it is a change whatever it says.
            if row is None:
                return False

            filaments = (
                None
                if one.accepted_filaments is None
                else [stored_filament(filament) for filament in one.accepted_filaments]
            )

            if row.is_included != one.is_included:
                return False

            if filaments is not None and filaments != row.accepted_filaments:
                return False

            if one.matching_group is not None and one.matching_group != row.matching_group:
                return False

        # A plate that was removed, or that a new part needs, comes in with the same choice.
        plates = self.plates(change.project_id).values()

        return self.chosen_plates(change).copies == {
            row.plate_id: 0 if row.is_removed else row.copies for row in plates
        }

    def chosen_plates(self, change: PartsChange) -> ChosenPlates:
        project = find_project(self._session, change.project_id)

        return part_choice.choose(self._session, project, change)


def _seconds(clock_time: str) -> int:
    hours, minutes = clock_time.split(":")

    return int(hours) * 3600 + int(minutes) * 60
