"""Adding the chosen models: new projects, or more copies in open ones. Nothing is reserved."""

from collections.abc import Collection, Mapping, Sequence
from functools import cached_property
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityEvent, Actor, LinkedItem
from filamentry.activity.sentences import change, counted
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.imports import service as imports
from filamentry.imports.contracts import PlateRequirement
from filamentry.library import service as library
from filamentry.library.contracts import PartInfo, PartKind
from filamentry.library.schemas_browse import ModelSummary
from filamentry.planner import plan_store
from filamentry.planner.builds import draft_rows, older_pieces
from filamentry.planner.builds.answers import begin_project
from filamentry.planner.builds.runs import match_copies
from filamentry.planner.builds.stored import OPEN, clock_of, has_accepted_plan, is_demo_project
from filamentry.planner.builds.wanted import (
    is_optional_plate,
    is_test_plate,
    parts_on,
    plates_for_parts,
)
from filamentry.planner.contracts import ItemRefusal
from filamentry.planner.items import MOST_COPIES
from filamentry.planner.models import ProjectPartRow, ProjectPlateRow, ProjectRow
from filamentry.planner.needs import model_needs
from filamentry.planner.plan_contracts import LinkKind
from filamentry.planner.plan_models import PlateLinkRow
from filamentry.planner.projects import PROJECT
from filamentry.planner.schemas_builds import ModelsAdded, NewProject, OlderPiecesView
from filamentry.planner.schemas_draft import AcceptedFilament, PartChoice
from filamentry.printer import service as printer
from filamentry.printer.contracts import SourceKind

MOST_OPEN_BUILDS = 9


def add_projects(session: Session, actor: Actor, models: Sequence[NewProject]) -> ModelsAdded:
    """All of them, or none. ``items.add_item`` stays the way for the plates of "Print again"."""
    model_ids = [one.model_id for one in models]

    if len(set(model_ids)) != len(model_ids):
        raise InvalidInputError("Choose each model once.")

    plan_store.lock_planner(session)
    # Two devices that add the same model fill one project, as in ``items.add_item``.
    library.lock_models_of_prints(session, model_ids=model_ids)
    summaries = {model.id: model for model in library.model_summaries(session, model_ids)}
    project_ids = []

    for new in models:
        model = summaries.get(new.model_id)

        if model is None:
            raise NotFoundError("This model does not exist.")

        project_ids.append(_Adding(session, actor, model, new).add())

    older_pieces.take_answers(session, list(zip(project_ids, models, strict=True)))

    return ModelsAdded(project_ids=project_ids, has_accepted_plan=has_accepted_plan(session))


def questions_for(session: Session, new: NewProject) -> OlderPiecesView:
    """Which older pieces Q21 has to ask about before this can be added. Writes nothing: the
    project is made and taken back, so it can't ask something else than adding would."""
    plan_store.lock_planner(session)
    library.lock_models_of_prints(session, model_ids=[new.model_id])
    models = library.model_summaries(session, [new.model_id])

    if not models:
        raise NotFoundError("This model does not exist.")

    tried = session.begin_nested()

    try:
        project_id = _Adding(session, OWNER, models[0], new).add()

        return OlderPiecesView(questions=older_pieces.open_questions(session, project_id))
    finally:
        tried.rollback()


def every_part(
    session: Session, model_id: UUID, included: Collection[UUID] | None = None
) -> list[PartChoice]:
    """The ticks of Q21. None: as it opens, without the optional ones."""
    parts = library.parts_of(session, model_id)

    if len(parts) < 2:
        return []

    return [
        PartChoice(
            part_id=part.part_id,
            is_included=part.kind is not PartKind.OPTIONAL
            if included is None
            else part.part_id in included,
        )
        for part in parts
    ]


class _Adding:
    """One model of the request."""

    def __init__(
        self, session: Session, actor: Actor, model: ModelSummary, new: NewProject
    ) -> None:
        self._session = session
        self._actor = actor
        self._model = model
        self._new = new
        self._parts = library.parts_of(session, model.id)
        self._plates = imports.plates_for_model(session, model.id)
        # Per plate how often it is printed for the parts of a project, worked out once.
        self._for_parts: dict[UUID, int] | None = None
        self._is_demo = model.is_demo and printer.source_state(session).kind is SourceKind.DEMO

    def add(self) -> UUID:
        self._check()
        project = None if self._new.is_another_one else self._open_project()
        is_new = project is None
        prints_before = 0

        if project is None:
            self._check_number_of_builds()
            project = ProjectRow(model_id=self._model.id, sets=self._new.sets)
            self._session.add(project)
            self._session.flush()
        else:
            prints_before = self._prints_of(project)
            project.sets += self._new.sets

        if project.sets > MOST_COPIES:
            self._refuse_too_many(MOST_COPIES - project.sets + self._new.sets)

        parts = self._write_parts(project)
        self._write_plates(project, parts, is_new=is_new)

        # A new version, also when only a plate changed.
        project.updated_at = utc_now()
        self._session.flush()
        self._record(project, prints_before, is_new=is_new)

        return project.id

    # --- Refusing ---

    def _check(self) -> None:
        if self._model.archived_at is not None:
            self._refuse(ItemRefusal.MODEL_ARCHIVED, "is archived. Put it back first.")

        if not self._model.standing.has_file and not self._plates:
            self._refuse("no_file", "has no file yet.")

        if not self._plates or not any(part.best_revision for part in self._parts):
            self._refuse("no_plates", "has no plates to print yet.")

        if len(self._parts) < 2:
            if self._new.parts:
                raise InvalidInputError(f"{self._model.name} has only one part.")

            return

        chosen = [one.part_id for one in self._new.parts]

        if not chosen:
            self._refuse(ItemRefusal.SEVERAL_PARTS, "has several parts. Choose which to print.")

        if len(set(chosen)) != len(chosen):
            raise InvalidInputError("Choose each part once.")

        if not set(chosen) <= {part.part_id for part in self._parts}:
            self._refuse("part_gone", "has other parts now. Choose them again.")

        if not any(one.is_included for one in self._new.parts):
            raise InvalidInputError("Choose at least one part.", code="no_part")

    def _refuse(self, code: str, detail: str) -> None:
        raise ConflictError(
            f"{self._model.name} {detail}",
            code=code,
            context={"model_id": str(self._model.id), "model_name": self._model.name},
        )

    def _refuse_too_many(self, most: int) -> None:
        raise ConflictError(
            f"{self._model.name} can be made at most {MOST_COPIES} times.",
            code=ItemRefusal.TOO_MANY_COPIES,
            context={"model_id": str(self._model.id), "most_sets": max(most, 0)},
        )

    def _check_number_of_builds(self) -> None:
        number = self._session.scalar(
            select(func.count())
            .select_from(ProjectRow)
            .where(ProjectRow.model_id == self._model.id, ProjectRow.state == OPEN)
        )

        if (number or 0) >= MOST_OPEN_BUILDS:
            raise ConflictError(
                f"Finish or stop one of the {MOST_OPEN_BUILDS} open builds first.",
                code="too_many_builds",
                context={"model_id": str(self._model.id)},
            )

    # --- Storing ---

    def _open_project(self) -> ProjectRow | None:
        """The newest open one, locked (D10, "Add models")."""
        return self._session.scalars(
            select(ProjectRow)
            .where(ProjectRow.model_id == self._model.id, ProjectRow.state == OPEN)
            .order_by(ProjectRow.created_at.desc(), ProjectRow.id.desc())
            .limit(1)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).first()

    def _write_parts(self, project: ProjectRow) -> list[ProjectPartRow]:
        """The project's own copy. More copies never change the number or purpose it has, but a
        part that is chosen now takes part from now on."""
        rows = {row.part_id: row for row in self._stored_parts(project)}
        choices = {one.part_id: one for one in self._new.parts}

        for part in self._parts:
            if part.best_revision is None:
                continue

            choice = choices.get(part.part_id)
            row = rows.get(part.part_id)

            if row is None:
                self._session.add(new_part(project.id, part, choice))
            elif choice is not None:
                row.is_included = row.is_included or choice.is_included
                write_choice(row, choice)

        self._session.flush()

        if len(self._parts) > 1:
            begin_project(
                self._session,
                project.id,
                {part.best_revision.revision_id for part in self._parts if part.best_revision},
                clock_of(self._session, is_demo=self._is_demo),
            )

        return self._stored_parts(project)

    def _stored_parts(self, project: ProjectRow) -> list[ProjectPartRow]:
        return list(
            self._session.scalars(
                select(ProjectPartRow)
                .where(ProjectPartRow.project_id == project.id)
                .order_by(ProjectPartRow.part_id)
            )
        )

    def _write_plates(
        self, project: ProjectRow, parts: list[ProjectPartRow], *, is_new: bool
    ) -> None:
        rows = {row.plate_id: row for row in plate_rows(self._session, project.id)}
        kinds = {part.part_id: part.kind for part in parts}
        on_plate = parts_on(self._session, self._plates)
        position = max((row.position for row in rows.values()), default=0)
        # What its prints are was decided when the first one was made.
        is_demo = self._is_demo if is_new else is_demo_project(self._session, project.id)

        for plate in self._plates:
            row = rows.get(plate.plate_id)
            already = 0 if row is None or row.is_removed else row.copies
            copies = self._copies_of(plate, project, parts, already)

            if copies == already:
                continue

            if copies > MOST_COPIES:
                self._refuse_too_many(0)

            if row is None:
                position += 1
                row = ProjectPlateRow(
                    project_id=project.id,
                    plate_id=plate.plate_id,
                    copies=copies,
                    is_optional=is_optional_plate(on_plate[plate.plate_id], kinds),
                    position=position,
                )
                self._session.add(row)
            else:
                row.copies = copies
                row.is_removed = False

            self._session.flush()
            match_copies(self._session, row, is_demo=is_demo)

            if already:
                draft_rows.raise_copies(self._session, project.id, plate.plate_id, copies - already)

        if not is_new:
            draft_rows.raise_sets(self._session, project.id, self._new.sets)

        if len(self._parts) > 1:
            add_first_checks(self._session, project.id, on_plate, kinds)

    def _copies_of(
        self,
        plate: PlateRequirement,
        project: ProjectRow,
        parts: list[ProjectPartRow],
        already: int,
    ) -> int:
        if len(self._parts) < 2:
            return already + self._times_per_model.get(plate.plate_id, 0) * self._new.sets

        if self._for_parts is None:
            self._for_parts = plates_for_parts(self._session, parts, self._plates, project.sets)

        return max(already, self._for_parts.get(plate.plate_id, 0))

    @cached_property
    def _times_per_model(self) -> dict[UUID, int]:
        """A model of one part prints each of its plates, as often as one model needs it."""
        needs = model_needs(self._session, [self._model.id])[self._model.id]
        known = {one.plate.plate_id: one.times for one in needs.plates if one.plate is not None}

        return known or {plate.plate_id: 1 for plate in self._plates}

    def _prints_of(self, project: ProjectRow) -> int:
        return sum(
            row.copies for row in plate_rows(self._session, project.id) if not row.is_removed
        )

    def _record(self, project: ProjectRow, before: int, *, is_new: bool) -> None:
        after = self._prints_of(project)
        what = LinkedItem("model", self._model.id, self._model.name)
        prints = counted(after, "print")
        activity.record(
            self._session,
            ActivityEvent(
                actor=self._actor,
                action="project.started" if is_new else "project.changed",
                target_type=PROJECT,
                target_id=project.id,
                sentence=t"Added {what} to your planning list" if is_new else t"Changed {what}",
                detail=f"{prints}." if is_new else f"{counted(before, 'print')} to {prints}.",
                changes={"prints": change(before, after)},
                facts={"model_id": str(self._model.id), "sets": project.sets},
            ),
        )


# --- Rows that "Parts and colours" writes too -----------------------------------------------------


def plate_rows(session: Session, project_id: UUID) -> list[ProjectPlateRow]:
    return list(
        session.scalars(
            select(ProjectPlateRow)
            .where(ProjectPlateRow.project_id == project_id)
            .order_by(ProjectPlateRow.position, ProjectPlateRow.id)
            .execution_options(populate_existing=True)
        )
    )


def write_choice(row: ProjectPartRow, choice: PartChoice) -> None:
    """What the owner said about colours. Nothing said leaves it as the project has it."""
    if choice.accepted_filaments is not None:
        row.accepted_filaments = [stored_filament(one) for one in choice.accepted_filaments]

    if choice.matching_group is not None:
        row.matching_group = choice.matching_group


def stored_filament(filament: AcceptedFilament) -> dict[str, str]:
    return filament.model_dump(mode="json")


def new_part(project_id: UUID, part: PartInfo, choice: PartChoice | None) -> ProjectPartRow:
    """The project's own copy of a part that has a file. The caller stores it."""
    assert part.best_revision is not None  # noqa: S101 - checked by the caller
    row = ProjectPartRow(
        project_id=project_id,
        part_id=part.part_id,
        revision_id=part.best_revision.revision_id,
        needed=part.quantity,
        kind=part.kind,
        is_included=part.kind is not PartKind.OPTIONAL if choice is None else choice.is_included,
    )

    if choice is not None:
        write_choice(row, choice)

    return row


def add_first_checks(
    session: Session,
    project_id: UUID,
    on_plate: dict[UUID, set[UUID]],
    kinds: Mapping[UUID, str],
) -> None:
    """Plates with only test prints get a fit check before everything else in their project (D5).
    The owner's own order stays: a plate that has any link is left as it is."""
    rows = [row for row in plate_rows(session, project_id) if not row.is_removed]
    tests = [row for row in rows if is_test_plate(on_plate.get(row.plate_id, set()), kinds)]
    others = [row for row in rows if row not in tests]
    linked = set(
        session.scalars(
            select(PlateLinkRow.after_id).where(PlateLinkRow.after_id.in_([row.id for row in rows]))
        )
    )
    session.add_all(
        PlateLinkRow(before_id=test.id, after_id=other.id, kind=kind)
        for test in tests
        for other in others
        if other.id not in linked
        for kind in LinkKind
    )
    session.flush()
