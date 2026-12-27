"""Writing changes of the draft into the projects, for accepting and for "What to print".

What belongs to a plan and to no project stays out: pins and which project goes first.
"""

from collections.abc import Iterable, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.planner.builds.adding import plate_rows, write_choice
from filamentry.planner.builds.draft_rows import project_of_run
from filamentry.planner.builds.links import Links
from filamentry.planner.builds.runs import match_copies, started_copies
from filamentry.planner.builds.stored import is_demo_project, lock_projects
from filamentry.planner.builds.wanted import is_optional_plate, parts_on, plates_for_parts
from filamentry.planner.models import ProjectPartRow, ProjectPlateRow, ProjectRow, RunRow
from filamentry.planner.plan_contracts import LinkKind
from filamentry.planner.plan_models import ApprovalRow, PlateLinkRow
from filamentry.planner.schemas_draft import (
    ApprovalChange,
    CopiesChange,
    DeadlineChange,
    DraftChange,
    FilamentChange,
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

MOST = 99


def projects_of(session: Session, changes: Iterable[DraftChange]) -> set[UUID]:
    """The projects that these changes are written into."""
    found: set[UUID] = set()

    for change in changes:
        if isinstance(change, PinChange | ProjectFirstChange):
            continue

        if isinstance(change, SpoolChange | ApprovalChange | LeftOutChange):
            project_id = project_of_run(session, change.run_id)
        else:
            project_id = change.project_id

        if project_id is not None:
            found.add(project_id)

    return found


def apply_changes(session: Session, changes: Sequence[DraftChange]) -> None:
    """Requires ``lock_planner``. One per field, in any order."""
    projects = lock_projects(session, projects_of(session, changes))

    for project_id, project in projects.items():
        of_project = [
            change for change in changes if getattr(change, "project_id", None) == project_id
        ]
        _apply_to_project(session, project, of_project)

    for change in changes:
        _apply_to_run(session, change)

    session.flush()


# --- One project ----------------------------------------------------------------------------------


def _apply_to_project(
    session: Session, project: ProjectRow, changes: Sequence[DraftChange]
) -> None:
    is_demo = is_demo_project(session, project.id)

    # First the parts, which choose plates and copies; what was said about one plate goes on top.
    for change in changes:
        if isinstance(change, PartsChange):
            write_parts(session, project, change)

    plates = {row.plate_id: row for row in plate_rows(session, project.id)}

    for change in changes:
        if isinstance(change, CopiesChange) and change.plate_id in plates:
            plates[change.plate_id].copies = change.copies

    for change in changes:
        _apply_to_plate(project, plates, change)

    links = Links.read(session, project.id)
    wanted = links.with_changes(changes)

    for row in plates.values():
        if row.is_removed:
            wanted = wanted.without(row.plate_id)

    _write_links(session, plates, links, wanted)
    session.flush()

    for row in plates.values():
        if row.is_removed:
            continue

        # What was printed or prints counts as a copy, whatever was asked.
        row.copies = max(row.copies, started_copies(session, project.id, row.plate_id), 1)
        match_copies(session, row, is_demo=is_demo)


def _apply_to_plate(
    project: ProjectRow, plates: dict[UUID, ProjectPlateRow], change: DraftChange
) -> None:
    if isinstance(change, DeadlineChange):
        project.deadline_at = change.deadline_at
        project.when_late = None if change.deadline_at is None else change.when_late
        return

    row = plates.get(getattr(change, "plate_id", None))  # type: ignore[arg-type]

    if row is None:
        return

    match change:
        case NeededChange():
            row.is_optional = change.is_optional
        case OvernightChange():
            row.overnight = change.overnight
        case RemovedChange():
            row.is_removed = change.is_removed
        case PrintAgainChange():
            row.copies = min(row.copies + change.times, MOST)
        case FilamentChange():
            row.filament_rules = rules_with(row.filament_rules, change)
        case _:
            pass


def rule_of(change: FilamentChange) -> dict[str, Any] | None:
    """As it is kept with the plate. None: any spool of the plate's own filament."""
    if change.always_spool_id is None and not (change.like_spool_id and change.same):
        return None

    return change.model_dump(
        mode="json", include={"channel", "always_spool_id", "like_spool_id", "same"}
    )


def rules_with(
    stored: list[dict[str, Any]] | None, change: FilamentChange
) -> list[dict[str, Any]] | None:
    others = [rule for rule in stored or [] if rule["channel"] != change.channel]
    rule = rule_of(change)
    rules = [*others, *([] if rule is None else [rule])]

    return sorted(rules, key=lambda one: int(one["channel"])) or None


def write_parts(session: Session, project: ProjectRow, change: PartsChange) -> None:
    """ "Parts and colours": other sets, parts and colours, and the plates that follow from them."""
    project.sets = change.sets
    choices = {one.part_id: one for one in change.parts}
    parts = list(
        session.scalars(
            select(ProjectPartRow)
            .where(ProjectPartRow.project_id == project.id)
            .order_by(ProjectPartRow.part_id)
        )
    )

    for part in parts:
        choice = choices.get(part.part_id)

        if choice is not None:
            part.is_included = choice.is_included
            write_choice(part, choice)

    session.flush()
    model_plates = imports.plates_for_model(session, project.model_id)
    wanted = plates_for_parts(session, parts, model_plates, project.sets)
    on_plate = parts_on(session, model_plates)
    kinds = {part.part_id: part.kind for part in parts}
    rows = {row.plate_id: row for row in plate_rows(session, project.id)}
    position = max((row.position for row in rows.values()), default=0)

    for row in rows.values():
        copies = max(wanted.pop(row.plate_id, 0), started_copies(session, project.id, row.plate_id))
        row.is_removed = copies == 0
        row.copies = max(copies, 1)

    for plate_id, copies in wanted.items():
        position += 1
        session.add(
            ProjectPlateRow(
                project_id=project.id,
                plate_id=plate_id,
                copies=min(copies, MOST),
                is_optional=is_optional_plate(on_plate.get(plate_id, set()), kinds),
                position=position,
            )
        )

    session.flush()


def _write_links(
    session: Session, plates: dict[UUID, ProjectPlateRow], before: Links, now: Links
) -> None:
    for kind, old, new in (
        (LinkKind.ORDER, before.order, now.order),
        (LinkKind.FIT, before.waiting, now.waiting),
    ):
        for first, second in sorted(old - new):
            session.execute(
                delete(PlateLinkRow).where(
                    PlateLinkRow.before_id == plates[first].id,
                    PlateLinkRow.after_id == plates[second].id,
                    PlateLinkRow.kind == kind,
                )
            )

        session.add_all(
            PlateLinkRow(before_id=plates[first].id, after_id=plates[second].id, kind=kind)
            for first, second in sorted(new - old)
            if first in plates and second in plates
        )

    session.flush()


# --- One planned print ----------------------------------------------------------------------------


def _apply_to_run(session: Session, change: DraftChange) -> None:
    if not isinstance(change, SpoolChange | ApprovalChange | LeftOutChange):
        return

    run = session.get(RunRow, change.run_id, populate_existing=True)

    # A second try that no accepted plan has yet. ``runs.store_planned`` makes it when one has.
    if run is None:
        return

    match change:
        case LeftOutChange():
            run.is_left_out = change.is_left_out
        case SpoolChange():
            run.chosen_spools = spools_with(run.chosen_spools, change)
        case ApprovalChange():
            _write_approval(session, run, change)


def spools_with(stored: list[dict[str, Any]], change: SpoolChange) -> list[dict[str, Any]]:
    of_channel = next((one for one in stored if one["channel"] == change.channel), None)
    others = [one for one in stored if one["channel"] != change.channel]

    if change.spool_id is None:
        return others

    # The same spool again keeps the OK that was given with it.
    is_same = of_channel is not None and of_channel["spool_id"] == str(change.spool_id)
    chosen = (
        of_channel
        if is_same and of_channel is not None
        else {"channel": change.channel, "spool_id": str(change.spool_id), "approved": None}
    )

    return sorted([*others, chosen], key=lambda one: int(one["channel"]))


def _write_approval(session: Session, run: RunRow, change: ApprovalChange) -> None:
    session.execute(
        delete(ApprovalRow).where(
            ApprovalRow.run_id == run.id, ApprovalRow.channel == change.channel
        )
    )

    if change.is_approved:
        session.add(
            ApprovalRow(
                run_id=run.id,
                channel=change.channel,
                material=change.material,
                colour_name=change.colour_name,
                estimate_id=change.estimate_id,
            )
        )
