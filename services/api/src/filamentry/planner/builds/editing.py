"""The page "What to print": every open project as it is with the draft."""

from collections import Counter
from collections.abc import Sequence
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, EstimateState, PlateRequirement
from filamentry.planner import draft, plan_store
from filamentry.planner.builds import draft_rows
from filamentry.planner.builds.applying import apply_changes
from filamentry.planner.builds.counted import CountedPieces
from filamentry.planner.builds.draft_checks import DraftChecks
from filamentry.planner.builds.draft_rows import READ
from filamentry.planner.builds.links import Links
from filamentry.planner.builds.plate_names import PlateNames
from filamentry.planner.builds.progress import ProjectStanding
from filamentry.planner.builds.row_status import status_of_print
from filamentry.planner.builds.stored import OPEN, has_accepted_plan, is_demo_project
from filamentry.planner.models import ProjectPlateRow, ProjectRow, RunRow
from filamentry.planner.schemas_builds import (
    ColourCount,
    EditLineView,
    EditPartView,
    EditPlateView,
    EditProjectView,
    EditTotals,
    EditView,
)
from filamentry.planner.schemas_draft import DraftChange, PinChange
from filamentry.spools import service as spools


def read_edit_page(session: Session) -> EditView:
    """Writes nothing: the draft is stored in the projects the way accepting does it, read, and
    taken back. So this page can't show something else than accepting would store."""
    plan_store.lock_planner(session)
    changes: list[DraftChange] = [
        READ.validate_python(value) for value in draft.used_changes(session).values()
    ]
    tried = session.begin_nested()

    try:
        apply_changes(session, changes)

        return _read(session, changes)
    finally:
        tried.rollback()


def _read(session: Session, changes: Sequence[DraftChange]) -> EditView:
    projects = session.scalars(
        select(ProjectRow)
        .where(ProjectRow.state == OPEN)
        .order_by(ProjectRow.created_at.desc(), ProjectRow.id.desc())
        .execution_options(populate_existing=True)
    ).all()
    accepted = plan_store.accepted_plan(session)
    places = {} if accepted is None else {run.run_id: run.place for run in accepted.runs}
    pins = {} if accepted is None else _pins(accepted.draft.values())
    pins |= {one.run_id: one.place for one in changes if isinstance(one, PinChange)}
    names = PlateNames(session, projects)
    views = [_Project(session, project, names, pins) for project in projects]
    waits = any(view.has_open_prints for view in views)

    # In the order of the plan, then the newest first.
    def order(view: _Project) -> tuple[bool, int]:
        of_plan = [place for run in view.standing.runs if (place := places.get(run.id))]

        return (not of_plan, min(of_plan, default=0))

    return EditView(
        draft_version=draft_rows.version_of(session),
        has_changes=bool(changes),
        can_calculate=bool(changes) or (waits and not has_accepted_plan(session)),
        projects=[view.view() for view in sorted(views, key=order)],
    )


def _pins(stored: Any) -> dict[UUID, int | None]:
    changes = [READ.validate_python(value) for value in stored]

    return {one.run_id: one.place for one in changes if isinstance(one, PinChange)}


class _Project:
    def __init__(
        self,
        session: Session,
        project: ProjectRow,
        names: PlateNames,
        pins: dict[UUID, int | None],
    ) -> None:
        self._session = session
        self._project = project
        self._names = names
        self._pins = pins
        self.standing = ProjectStanding(
            session, project, CountedPieces.read(session, project.model_id)
        )
        self._links = Links.read(session, project.id)
        self._checks = DraftChecks(session)
        self._plates = [row for row in self.standing.plates if not row.is_removed]
        self._words = _RuleWords(session)

    @property
    def has_open_prints(self) -> bool:
        return any(self._open_runs(row) for row in self._plates)

    def _open_runs(self, row: ProjectPlateRow) -> list[RunRow]:
        return [
            run
            for run in self.standing.runs
            if run.plate_id == row.plate_id and run.id not in self.standing.attempts
        ]

    def view(self) -> EditProjectView:
        project = self._project
        needed = [row for row in self._plates if not row.is_optional]

        return EditProjectView(
            project_id=project.id,
            model_id=project.model_id,
            name=self._names.project_name(project.id),
            has_several_parts=self.standing.has_several_parts,
            sets=project.sets,
            is_demo=is_demo_project(self._session, project.id),
            deadline_at=project.deadline_at,
            when_late=project.when_late,
            colours=self._colours(),
            needed=self._totals(needed),
            with_optional=None if len(needed) == len(self._plates) else self._totals(self._plates),
            parts=[
                EditPartView(part_id=part.part_id, is_included=part.is_included)
                for part in self.standing.parts
            ],
            plates=[self._plate(row) for row in self._plates],
        )

    def _colours(self) -> list[ColourCount]:
        """How many plates per colour of their slice. One with two colours counts under both."""
        counts: Counter[tuple[str | None, str | None]] = Counter()

        for row in self._plates:
            plate = self._names.plates.get(row.plate_id)
            counts.update({(_colour(one), one.colour_hex) for one in _used(plate)})

        return [
            ColourCount(colour_name=name, colour_hex=code, plates=plates)
            for (name, code), plates in counts.most_common()
        ]

    def _totals(self, rows: Sequence[ProjectPlateRow]) -> EditTotals:
        """Of what is still to print."""
        prints = 0
        grams = Decimal(0)
        duration_s = 0
        without = []

        for row in rows:
            runs = [run for run in self._open_runs(row) if not run.is_left_out]
            plate = self._names.plates.get(row.plate_id)

            if not runs:
                continue

            is_current = plate is not None and imports.counts(plate)
            of_plate = [] if plate is None else [one.grams for one in _used(plate)]

            if plate is None or not is_current or plate.duration_s is None or None in of_plate:
                without.append(self._names.view(runs[0], self.standing.runs))
                continue

            prints += len(runs)
            grams += len(runs) * sum((one for one in of_plate if one is not None), Decimal(0))
            duration_s += len(runs) * plate.duration_s

        is_known = prints > 0 or not without

        return EditTotals(
            plates=prints,
            grams=grams if is_known else None,
            duration_s=duration_s if is_known else None,
            without=without,
        )

    def _plate(self, row: ProjectPlateRow) -> EditPlateView:
        plate = self._names.plates.get(row.plate_id)
        runs = [run for run in self.standing.runs if run.plate_id == row.plate_id]
        open_runs = self._open_runs(row)
        started = {run.copy_number for run in runs if run.id in self.standing.attempts}
        can_be_changed = bool(open_runs)
        followers = self._links.followers(row.plate_id) | {row.plate_id}
        duration_s = None if plate is None else plate.duration_s

        return EditPlateView(
            plate_id=row.plate_id,
            number=self._names.number(self._project.id, row.plate_id),
            name=None if plate is None else plate.name,
            part_names=self._names.part_names(row.plate_id),
            run_ids=[run.id for run in runs],
            status=None if can_be_changed else status_of_print(self.standing, runs),
            can_be_changed=can_be_changed,
            can_be_removed=not started and len(self._plates) > 1,
            copies=row.copies,
            fewest_copies=len(started),
            is_optional=row.is_optional,
            overnight=row.overnight,
            never_overnight_is_possible=self._checks.never_overnight_is_possible(duration_s),
            after_plate_ids=sorted(self._links.after(row.plate_id)),
            can_go_after=[one.plate_id for one in self._plates if one.plate_id not in followers],
            waits_for_fit_of=sorted(self._links.checks_before(row.plate_id)),
            has_fit_check=bool(self._links.waiting_for(row.plate_id)),
            is_left_out=bool(open_runs) and all(run.is_left_out for run in open_runs),
            pinned_places=sorted(
                place for run in open_runs if (place := self._pins.get(run.id)) is not None
            ),
            lines=[self._line(row, plate, one) for one in _used(plate)] if plate else [],
            duration_s=duration_s,
            waste_missing=plate is not None and plate.colour_change_waste is not None,
        )

    def _line(
        self, row: ProjectPlateRow, plate: PlateRequirement, channel: ChannelRequirement
    ) -> EditLineView:
        rules = {rule["channel"]: rule for rule in row.filament_rules or ()}

        return EditLineView(
            channel=channel.channel,
            material=channel.material,
            colour_name=_colour(channel),
            colour_hex=channel.colour_hex,
            grams=channel.grams,
            estimate_state=None if plate.state is None else EstimateState(plate.state.state),
            rule=self._words.rule(channel, rules.get(channel.channel)),
        )


class _RuleWords:
    """Which spools a plate may use: "Any black PETG", "Matte black PETG", "Always Black C"."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def rule(self, channel: ChannelRequirement, rule: dict[str, Any] | None) -> str:
        names = [one for one in (_colour(channel), channel.material) if one]
        filament = " ".join([names[0].lower(), *names[1:]]) if len(names) > 1 else "".join(names)

        if rule is None:
            return f"Any {filament or 'spool'}"

        if rule["always_spool_id"] is not None:
            found = spools.list_stock(self._session, [UUID(rule["always_spool_id"])])

            return f"Always {found[0].label}" if found else "Always a spool that is gone"

        found = spools.list_stock(self._session, [UUID(rule["like_spool_id"])])

        if not found:
            return f"Any {filament}"

        same = [str(value) for one in rule["same"] if (value := getattr(found[0], one))]
        words = " ".join([*same, filament])

        return words[:1].upper() + words[1:]


def _used(plate: PlateRequirement | None) -> list[ChannelRequirement]:
    """A filament that is listed with a known 0 g isn't used."""
    return [] if plate is None else [one for one in plate.channels if one.grams != 0]


def _colour(channel: ChannelRequirement) -> str | None:
    return imports.colour_name(channel.colour_name, channel.colour_hex)
