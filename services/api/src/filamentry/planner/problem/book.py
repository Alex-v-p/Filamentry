"""Every planned print of the open projects, and what a finished one still prints, as it is now,
with the wishes of the owner on top.

One plate, one copy, one try is one planned print. What was printed decides whether a copy is done,
waits to be confirmed or needs another try. Nothing is stored here: a print that has no row yet gets
the identifier that it will have, so a preview and the proposal after it speak about the same print.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from functools import cached_property
from itertools import pairwise
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.imports.contracts import PlateRequirement
from filamentry.library import service as library
from filamentry.library.contracts import PartKind
from filamentry.planner.builds import part_choice
from filamentry.planner.builds.counted import good_piece_rows
from filamentry.planner.builds.progress import standing_of
from filamentry.planner.builds.runs import new_run_id, run_id_of
from filamentry.planner.builds.stored import FINISHED, OPEN, runs_in_accepted_plan
from filamentry.planner.contracts import PlannedSpool
from filamentry.planner.fit_rule import open_test, print_fits
from filamentry.planner.items import read_spool
from filamentry.planner.models import ProjectPartRow, ProjectPlateRow, ProjectRow, QueueRow, RunRow
from filamentry.planner.plan_contracts import FitCheckAnswer, LinkKind
from filamentry.planner.plan_models import (
    FitAnswerRow,
    PieceRow,
    PlateLinkRow,
    ProjectRevisionRow,
)
from filamentry.planner.problem.wishes import Wishes
from filamentry.planner.schemas_draft import (
    AfterChange,
    ApprovalChange,
    CopiesChange,
    DeadlineChange,
    FilamentChange,
    FitCheckChange,
    LeftOutChange,
    NeededChange,
    OvernightChange,
    PartsChange,
    PrintAgainChange,
    ProjectFirstChange,
    RemovedChange,
    SpoolChange,
)
from filamentry.printer import attempts
from filamentry.printer import service as printer
from filamentry.printer.contracts import AttemptState, AttemptSummary, OwnerResult, SourceKind


class Stage(StrEnum):
    """How far one planned print is."""

    OPEN = "open"
    PRINTING = "printing"
    TO_CONFIRM = "to_confirm"
    DONE = "done"
    # Confirmed without all of its pieces.
    NOT_GOOD = "not_good"


@dataclass(frozen=True)
class RunInBook:
    run_id: UUID
    project_id: UUID | None
    plate_id: UUID
    copy_number: int
    try_number: int
    is_demo: bool
    stage: Stage
    attempt: AttemptSummary | None = None
    retry_of_id: UUID | None = None
    is_left_out: bool = False  # by the owner
    is_optional: bool = False
    overnight: str = "as_rules"
    chosen_spools: tuple[PlannedSpool, ...] = ()
    # The repeat after a fit check, while there is no new slice.
    waits_for_slice: bool = False
    not_before: datetime | None = None
    is_stored: bool = True

    @property
    def is_open(self) -> bool:
        return self.stage is Stage.OPEN


@dataclass(frozen=True)
class FitCheck:
    """Plates that wait until the owner has said that the parts of one plate fit."""

    test_run_id: UUID
    waiting_run_ids: tuple[UUID, ...]
    # False: the test went wrong and no second try can be planned yet, so nothing is coming whose
    # fit can be checked.
    can_be_checked: bool = True


@dataclass(frozen=True)
class ProjectInBook:
    project_id: UUID
    model_id: UUID
    name: str | None
    created_at: datetime
    version: int
    deadline_at: datetime | None
    must_meet_deadline: bool
    # Per part the colours that the owner accepts. None: the part has no such list.
    accepted_colours: Mapping[UUID, tuple[tuple[str, str], ...] | None]
    older_revisions_allowed: frozenset[UUID]
    # Then the book only has the plates that the accepted plan still prints for it.
    is_finished: bool = False


@dataclass
class Book:
    projects: dict[UUID, ProjectInBook] = field(default_factory=dict)
    runs: dict[UUID, RunInBook] = field(default_factory=dict)
    plates: dict[UUID, PlateRequirement] = field(default_factory=dict)
    # A print of the first plate comes before one of the second.
    order: list[tuple[UUID, UUID]] = field(default_factory=list)
    fit_checks: list[FitCheck] = field(default_factory=list)
    first_project_id: UUID | None = None
    filament_rules: dict[tuple[UUID, int], FilamentChange] = field(default_factory=dict)
    # Which part a revision belongs to.
    part_of: dict[UUID, UUID] = field(default_factory=dict)
    # The revision that each one became one with when parts were merged, else itself.
    kept_as: dict[UUID, UUID] = field(default_factory=dict)

    @property
    def open_runs(self) -> list[RunInBook]:
        """What can be planned. Left out by the owner isn't."""
        return [run for run in self.runs.values() if run.is_open and not run.is_left_out]

    @property
    def started_runs(self) -> list[RunInBook]:
        started = [run for run in self.runs.values() if not run.is_open]

        return sorted(started, key=_started_key)

    def fit_check_before(self, run_id: UUID) -> UUID | None:
        """The print whose fit check this one waits for."""
        for check in self.fit_checks:
            if run_id in check.waiting_run_ids:
                return check.test_run_id

        return None


def _started_key(run: RunInBook) -> tuple[bool, float, str]:
    started_at = None if run.attempt is None else run.attempt.started_at

    return (
        started_at is None,
        0 if started_at is None else started_at.timestamp(),
        str(run.run_id),
    )


# --- Reading --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Try:
    """A stored planned print, or one that has to be made."""

    run_id: UUID
    copy_number: int
    try_number: int
    is_demo: bool
    is_left_out: bool = False
    chosen_spools: tuple[PlannedSpool, ...] = ()
    retry_of_id: UUID | None = None
    is_stored: bool = True


class BookReader:
    """Reads all open projects at once, and finished ones with something left to print in the
    accepted plan, such as an optional plate (D10, "A finished build stays finished").

    ``misfits``: tests that don't fit, not saved yet, each with the moment its new version is ready.
    """

    def __init__(
        self,
        session: Session,
        wishes: Wishes,
        *,
        misfits: Mapping[UUID, datetime | None] | None = None,
        planned_estimates: Mapping[UUID, UUID | None] | None = None,
        for_schedule: bool = False,
    ) -> None:
        self._session = session
        self._for_schedule = for_schedule
        self._wishes = wishes
        self._misfits = dict(misfits or {})
        # The figures each print had in the accepted plan: other ones are a new slice.
        self._planned_estimates = dict(planned_estimates or {})
        self._source = printer.source_state(session)
        self._book = Book()

    def read(self) -> Book:
        self._in_accepted_plan = runs_in_accepted_plan(self._session)
        in_plan = select(RunRow.project_id).where(RunRow.id.in_(self._in_accepted_plan))
        rows = self._session.scalars(
            select(ProjectRow)
            .where(
                (ProjectRow.state == OPEN)
                | (ProjectRow.state == FINISHED) & ProjectRow.id.in_(in_plan)
            )
            .order_by(ProjectRow.created_at, ProjectRow.id)
            .execution_options(populate_existing=True)
        ).all()
        self._queue = {
            wish.id: wish
            for wish in self._session.scalars(
                select(QueueRow)
                .where(QueueRow.id.in_([row.id for row in rows]))
                .order_by(QueueRow.promoted_at.desc().nulls_last(), QueueRow.id)
                .execution_options(populate_existing=True)
            )
        }
        self._load(rows)

        for row in rows:
            self._add_project(row)

        self._add_loose_prints()
        self._add_first_project()

        return self._book

    def _load(self, rows: Sequence[ProjectRow]) -> None:
        session = self._session
        ids = [row.id for row in rows]
        self._plates_of = _grouped(
            session.scalars(
                select(ProjectPlateRow)
                .where(ProjectPlateRow.project_id.in_(ids))
                .order_by(ProjectPlateRow.position, ProjectPlateRow.id)
                .execution_options(populate_existing=True)
            ),
            lambda row: row.project_id,
        )
        self._parts_of = _grouped(
            session.scalars(
                select(ProjectPartRow)
                .where(ProjectPartRow.project_id.in_(ids))
                .order_by(ProjectPartRow.part_id)
                .execution_options(populate_existing=True)
            ),
            lambda row: row.project_id,
        )
        run_rows = session.scalars(
            select(RunRow)
            .where(RunRow.project_id.in_(ids) | RunRow.project_id.is_(None))
            .order_by(RunRow.copy_number, RunRow.try_number, RunRow.id)
            .execution_options(populate_existing=True)
        ).all()
        self._runs_of = _grouped(run_rows, lambda row: row.project_id)
        run_ids = [row.id for row in run_rows]
        self._attempts = {
            one.planned_run_id: one
            for one in printer.attempts_for_runs(session, run_ids)
            if one.planned_run_id is not None
        }
        self._answers = _grouped(
            session.scalars(select(FitAnswerRow).where(FitAnswerRow.run_id.in_(run_ids))),
            lambda row: row.run_id,
        )
        self._revision_answers = _grouped(
            session.scalars(
                select(ProjectRevisionRow).where(ProjectRevisionRow.project_id.in_(ids))
            ),
            lambda row: row.project_id,
        )
        self._links = session.scalars(select(PlateLinkRow).order_by(PlateLinkRow.id)).all()
        self._names = {
            model.id: model.name
            for model in library.model_summaries(session, list({row.model_id for row in rows}))
        }
        self._pieces = good_piece_rows(session)
        self._load_plates(rows, run_rows)

    def _load_plates(self, rows: Sequence[ProjectRow], run_rows: Sequence[RunRow]) -> None:
        plate_ids = {row.plate_id for of_project in self._plates_of.values() for row in of_project}
        plate_ids |= {row.plate_id for row in run_rows}
        self._book.plates = imports.plate_requirements(self._session, sorted(plate_ids))

        for model_id in {row.model_id for row in rows}:
            names = library.every_revision_of(self._session, model_id)
            self._book.kept_as |= {one: name.shown_id for one, name in names.items()}

        # Other parts can ask for plates that the project doesn't have yet.
        for row in rows:
            if self._wishes.get(PartsChange, row.id) is not None:
                found = imports.plates_for_model(self._session, row.model_id)
                self._book.plates |= {plate.plate_id: plate for plate in found}

        revision_ids = {
            content.revision_id
            for plate in self._book.plates.values()
            for content in plate.contents
        }
        revision_ids |= {
            content.revision_id for one in self._attempts.values() for content in one.contents
        }
        revision_ids |= {piece.revision_id for piece in self._pieces}
        self._book.part_of = {
            revision_id: ref.part_id
            for revision_id, ref in library.revision_refs(
                self._session, sorted(revision_ids)
            ).items()
        }

    # --- One project ---------------------------------------------------------------------------

    def _add_project(self, row: ProjectRow) -> None:
        deadline = self._wishes.get(DeadlineChange, row.id)
        deadline_at = row.deadline_at if deadline is None else deadline.deadline_at
        when_late = row.when_late if deadline is None else deadline.when_late
        parts = self._wanted_parts(row)
        plates = self._wanted_plates(row)
        runs = self._runs_of_project(row, plates, parts)
        is_finished = row.state == FINISHED

        if is_finished:
            runs = self._left_of_finished(row, runs)

            if not any(run.is_open for run in runs):
                return

        self._book.projects[row.id] = ProjectInBook(
            project_id=row.id,
            model_id=row.model_id,
            name=self._names.get(row.model_id),
            created_at=row.created_at,
            version=row.version,
            deadline_at=deadline_at,
            must_meet_deadline=deadline_at is not None and when_late == "do_not_plan",
            accepted_colours={part.part_id: part.colours for part in parts},
            older_revisions_allowed=frozenset(
                answer.revision_id
                for answer in self._revision_answers[row.id]
                if answer.may_be_printed
            ),
            is_finished=is_finished,
        )

        wish = self._queue.get(row.id)
        for run in runs:
            # Skip affects future proposals. Keep accepted reservations and live work intact.
            if wish and (wish.skipped or wish.removed) and run.is_open:
                run = replace(run, is_left_out=True)
            self._book.runs[run.run_id] = run

        self._add_filament_rules(row, plates)
        self._add_links(row, runs)

    def _wanted_parts(self, row: ProjectRow) -> list[_WantedPart]:
        change = self._wishes.get(PartsChange, row.id)
        chosen = {} if change is None else {one.part_id: one for one in change.parts}
        sets = row.sets if change is None else change.sets
        parts: list[_WantedPart] = []

        for part in self._parts_of[row.id]:
            choice = chosen.get(part.part_id)
            colours = (
                None
                if part.accepted_filaments is None
                else tuple(
                    (one["material"] or "", one["colour_name"] or "")
                    for one in part.accepted_filaments
                )
            )

            if choice is not None and choice.accepted_filaments is not None:
                colours = tuple(
                    (one.material, one.colour_name) for one in choice.accepted_filaments
                )

            is_test = part.kind == PartKind.TEST
            parts.append(
                _WantedPart(
                    part_id=part.part_id,
                    revision_id=part.revision_id,
                    kind=PartKind(part.kind),
                    # A test is printed once, however many models are made.
                    pieces=part.needed * (1 if is_test else sets),
                    is_included=part.is_included if choice is None else choice.is_included,
                    colours=colours,
                )
            )

        return parts

    def _wanted_plates(self, row: ProjectRow) -> list[_WantedPlate]:
        plates: list[_WantedPlate] = []
        # "Parts and colours" was changed: as accepting stores it. 0: out of the project.
        parts_change = self._wishes.get(PartsChange, row.id)
        by_parts = (
            None
            if parts_change is None
            else dict(part_choice.choose(self._session, row, parts_change).copies)
        )

        for plate in self._plates_of[row.id]:
            about = (row.id, plate.plate_id)
            copies_change = self._wishes.get(CopiesChange, *about)
            removed = self._wishes.get(RemovedChange, *about)
            again = self._wishes.get(PrintAgainChange, *about)
            needed = self._wishes.get(NeededChange, *about)
            overnight = self._wishes.get(OvernightChange, *about)
            copies = plate.copies
            is_removed = plate.is_removed

            if by_parts is not None:
                copies = by_parts.pop(plate.plate_id, 0)
                is_removed = copies == 0

            if copies_change is not None:
                copies = copies_change.copies

            if removed is not None:
                is_removed = removed.is_removed

            plates.append(
                _WantedPlate(
                    link_id=plate.id,
                    plate_id=plate.plate_id,
                    copies=0 if is_removed else copies,
                    again=0 if is_removed or again is None else again.times,
                    is_optional=plate.is_optional if needed is None else needed.is_optional,
                    overnight=plate.overnight if overnight is None else overnight.overnight,
                    filament_rules=tuple(plate.filament_rules or ()),
                )
            )

        for plate_id, copies in sorted((by_parts or {}).items()):
            plates.append(_WantedPlate(link_id=None, plate_id=plate_id, copies=copies))

        return plates

    def _left_of_finished(self, row: ProjectRow, runs: list[RunInBook]) -> list[RunInBook]:
        """Without the plates that the accepted plan doesn't print, and those that would only give
        spares: a lower number, or a spare of another project, finished it."""
        missing = standing_of(self._session, row).missing()
        wanted = {part.part_id for part in self._parts_of[row.id] if part.is_included}

        def is_left(run: RunInBook) -> bool:
            if not {run.run_id, run.retry_of_id} & self._in_accepted_plan:
                return False

            plate = self._book.plates.get(run.plate_id)

            if run.is_optional or plate is None or not plate.contents_known:
                return True

            parts = {self._book.part_of.get(one.revision_id) for one in plate.contents} & wanted

            return any(missing.get(part_id, 0) > 0 for part_id in parts if part_id is not None)

        return [run for run in runs if not run.is_open or is_left(run)]

    # --- Its prints ----------------------------------------------------------------------------

    def _runs_of_project(
        self, row: ProjectRow, plates: list[_WantedPlate], parts: list[_WantedPart]
    ) -> list[RunInBook]:
        stored = _grouped(self._runs_of[row.id], lambda run: run.plate_id)
        pieces = _Pieces(self._book, row.id, parts, self._revision_answers[row.id], self._pieces)
        is_demo = any(run.is_demo for run in self._runs_of[row.id])
        found: list[tuple[_WantedPlate, RunInBook]] = []
        # Printed ones first: they are why a later one is needed or not.
        lasts: list[tuple[_WantedPlate, RunInBook]] = []

        for plate in plates:
            for tries in self._copies_of(row.id, plate, stored[plate.plate_id], is_demo=is_demo):
                runs = self._still_wanted([self._as_run(row.id, plate, one) for one in tries])
                found += [(plate, run) for run in runs]
                lasts.append((plate, runs[-1]))

        for _, run in found:
            pieces.count(run)

        for plate, run in lasts:
            if self._retry_removed(run):
                continue
            if not self._went_wrong(run) or not pieces.are_missing(
                run, is_misfit=self._is_misfit(run.run_id)
            ):
                continue

            # The queue owns this intention even with unknown use. Until follow has
            # saved its identity, a calculation must not allocate another try against
            # an unsettled print. Stored retries go through the ordinary stock checks.
            if (
                self._for_schedule
                and run.attempt is not None
                and not self._is_misfit(run.run_id)
                and run.attempt.attempt_id in self._unsettled
            ):
                continue

            retry = self._retry(plate, run)
            pieces.count(retry)
            found.append((plate, retry))

        kept = {run.run_id for _, run in found} - pieces.not_needed(
            [run for _, run in found if run.is_open]
        )

        return [run for _, run in found if run.run_id in kept and self._is_of_this_source(run)]

    @cached_property
    def _unsettled(self) -> set[UUID]:
        return {one.attempt_id for one in printer.unsettled_prints(self._session)}

    def _retry_removed(self, run: RunInBook) -> bool:
        wish = self._queue.get(run.project_id) if run.project_id else None
        return bool(
            wish and run.attempt and str(run.attempt.attempt_id) in (wish.dismissed_retries or ())
        )

    def _still_wanted(self, tries: list[RunInBook]) -> list[RunInBook]:
        """Without a second try whose first one turned out to be good after all."""
        return tries[:1] + [
            run
            for before, run in pairwise(tries)
            if not run.is_open
            or (
                not self._retry_removed(before)
                and (before.stage is Stage.NOT_GOOD or self._is_misfit(before.run_id))
            )
        ]

    def _is_of_this_source(self, run: RunInBook) -> bool:
        """A sample print is only planned while the recorded demo is the source (D5)."""
        return not run.is_demo or self._source.kind is SourceKind.DEMO

    def _copies_of(
        self, project_id: UUID, plate: _WantedPlate, rows: list[RunRow], *, is_demo: bool
    ) -> list[list[_Try]]:
        """The tries of each wanted copy, the last one last."""
        by_copy = _grouped(rows, lambda row: row.copy_number)
        copies = sorted(by_copy, key=lambda number: self._copy_key(project_id, by_copy[number]))
        started = [
            number for number in copies if any(row.id in self._attempts for row in by_copy[number])
        ]
        # What was printed stays, also when fewer copies are wanted now.
        wanted = max(plate.copies + plate.again, len(started))
        chosen = copies[:wanted]
        taken = {row.id for row in rows}
        following = max(by_copy, default=0) + 1
        tries = [
            [
                _Try(
                    run_id=row.id,
                    copy_number=row.copy_number,
                    try_number=row.try_number,
                    is_demo=row.is_demo,
                    is_left_out=row.is_left_out,
                    chosen_spools=tuple(read_spool(one) for one in row.chosen_spools),
                    retry_of_id=row.retry_of_id,
                )
                for row in by_copy[number]
            ]
            for number in sorted(chosen)
        ]
        tries += [
            [
                _Try(
                    run_id=new_run_id(project_id, plate.plate_id, number, 1, taken),
                    copy_number=number,
                    try_number=1,
                    is_demo=is_demo,
                    is_stored=False,
                )
            ]
            for number in range(following, following + wanted - len(chosen))
        ]

        return tries

    def _copy_key(self, project_id: UUID, tries: list[RunRow]) -> tuple[bool, bool, int]:
        """Printed copies first, then those the owner added, then those of an earlier proposal."""
        first = tries[0]
        is_calculated = first.id == run_id_of(
            project_id, first.plate_id, first.copy_number, first.try_number
        )

        return (
            not any(row.id in self._attempts for row in tries),
            is_calculated,
            first.copy_number,
        )

    def _as_run(self, project_id: UUID, plate: _WantedPlate, one: _Try) -> RunInBook:
        attempt = self._attempts.get(one.run_id)
        stage = self._stage_of(one.run_id, attempt)
        left_out = self._wishes.get(LeftOutChange, one.run_id)
        waits_for_slice, not_before = self._waiting(one.retry_of_id, plate.plate_id)

        return RunInBook(
            run_id=one.run_id,
            project_id=project_id,
            plate_id=plate.plate_id,
            copy_number=one.copy_number,
            try_number=one.try_number,
            is_demo=one.is_demo,
            stage=stage,
            attempt=attempt,
            retry_of_id=one.retry_of_id,
            is_left_out=stage is Stage.OPEN
            and (one.is_left_out if left_out is None else left_out.is_left_out),
            is_optional=plate.is_optional,
            overnight=plate.overnight,
            chosen_spools=self._chosen_spools(one),
            waits_for_slice=waits_for_slice,
            not_before=not_before,
            is_stored=one.is_stored,
        )

    def _chosen_spools(self, one: _Try) -> tuple[PlannedSpool, ...]:
        """What was chosen with "Add to plan". The draft's own choices are looked up apart."""
        return tuple(
            spool
            for spool in one.chosen_spools
            if self._wishes.get(SpoolChange, one.run_id, spool.channel) is None
            and self._wishes.get(ApprovalChange, one.run_id, spool.channel) is None
        )

    def _stage_of(self, run_id: UUID, attempt: AttemptSummary | None) -> Stage:
        if attempt is None:
            return Stage.OPEN

        if attempt.state is AttemptState.RUNNING:
            return Stage.PRINTING

        # A printer report alone is not the owner's verdict. Grams can come later.
        if attempt.owner_result in (None, OwnerResult.UNKNOWN):
            return Stage.TO_CONFIRM
        if not attempt.usage_confirmed and attempt.state is AttemptState.FAILED:
            recorded = attempts.get_attempt(self._session, attempt.attempt_id)
            if recorded.owner_result == OwnerResult.FAILED:
                return Stage.NOT_GOOD

        if not attempt.usage_confirmed or attempt.state is AttemptState.ENDED_UNKNOWN:
            return Stage.TO_CONFIRM

        if self._is_misfit(run_id):
            return Stage.NOT_GOOD

        if attempt.state is not AttemptState.SUCCEEDED:
            return Stage.NOT_GOOD

        # Good, and nobody knows what was on it: it isn't planned again.
        if not attempt.contents_known:
            return Stage.DONE

        is_short = any(
            content.good is not None and content.good < content.copies
            for content in attempt.contents
        )

        return Stage.NOT_GOOD if is_short else Stage.DONE

    def _is_misfit(self, run_id: UUID) -> bool:
        return run_id in self._misfits or any(
            answer.answer == FitCheckAnswer.DOES_NOT_FIT for answer in self._answers[run_id]
        )

    def _went_wrong(self, run: RunInBook) -> bool:
        if run.attempt is None or run.stage is Stage.PRINTING:
            return False

        return run.stage is Stage.NOT_GOOD or self._is_misfit(run.run_id)

    def _retry(self, plate: _WantedPlate, run: RunInBook) -> RunInBook:
        assert run.project_id is not None  # noqa: S101 - only prints of a project are tried again
        number = run.try_number + 1
        taken = {row.id for row in self._runs_of[run.project_id] if row.plate_id == run.plate_id}
        run_id = new_run_id(run.project_id, run.plate_id, run.copy_number, number, taken)
        left_out = self._wishes.get(LeftOutChange, run_id)
        waits_for_slice, not_before = self._waiting(run.run_id, run.plate_id)

        return replace(
            run,
            run_id=run_id,
            try_number=number,
            stage=Stage.OPEN,
            attempt=None,
            retry_of_id=run.run_id,
            is_left_out=left_out is not None and left_out.is_left_out,
            is_optional=plate.is_optional,
            overnight=plate.overnight,
            chosen_spools=(),
            waits_for_slice=waits_for_slice,
            not_before=not_before,
            is_stored=False,
        )

    def _waiting(self, retry_of_id: UUID | None, plate_id: UUID) -> tuple[bool, datetime | None]:
        """Whether this is the repeat of a test that didn't fit, without its new slice yet, and
        when that is ready."""
        if retry_of_id is None or not self._is_misfit(retry_of_id):
            return False, None

        answers = [
            answer
            for answer in self._answers[retry_of_id]
            if answer.answer == FitCheckAnswer.DOES_NOT_FIT
        ]
        plate = self._book.plates.get(plate_id)
        kept_as = self._book.kept_as
        in_use = (
            set()
            if plate is None
            else {kept_as.get(one.revision_id, one.revision_id) for one in plate.contents}
        )
        # A merge of parts gives a revision another name, not another shape.
        has_new_revision = bool(answers) and not in_use & {
            kept_as.get(one.revision_id, one.revision_id) for one in answers
        }
        planned_with = self._planned_estimates.get(retry_of_id)
        if planned_with is None and answers:
            planned_with = min(answers, key=lambda one: (one.created_at, one.id)).failed_estimate_id
        has_new_figures = (
            plate is not None
            and planned_with is not None
            and plate.estimate_id is not None
            and plate.estimate_id != planned_with
        )
        is_current = plate is not None and imports.counts(plate)

        if is_current and (has_new_revision or has_new_figures):
            return False, None

        moments = [one.new_version_at for one in answers]
        moments += [self._misfits[retry_of_id]] if retry_of_id in self._misfits else []
        known = [moment for moment in moments if moment is not None]

        return True, max(known) if known else None

    # --- Rules and order -----------------------------------------------------------------------

    def _add_filament_rules(self, row: ProjectRow, plates: list[_WantedPlate]) -> None:
        for plate in plates:
            stored = [
                FilamentChange.model_validate(
                    {**rule, "kind": "filament", "project_id": row.id, "plate_id": plate.plate_id}
                )
                for rule in plate.filament_rules
            ]
            changed = [
                change
                for change in self._wishes.of_kind(FilamentChange)
                if (change.project_id, change.plate_id) == (row.id, plate.plate_id)
            ]

            for rule in [*stored, *changed]:
                for run in self._book.runs.values():
                    if (run.project_id, run.plate_id) == (row.id, plate.plate_id):
                        self._book.filament_rules[run.run_id, rule.channel] = rule

    def _add_links(self, row: ProjectRow, runs: list[RunInBook]) -> None:
        plate_of_link = {plate.id: plate.plate_id for plate in self._plates_of[row.id]}
        pairs: dict[str, set[tuple[UUID, UUID]]] = {LinkKind.ORDER: set(), LinkKind.FIT: set()}

        for link in self._links:
            if link.before_id in plate_of_link and link.after_id in plate_of_link:
                pair = (plate_of_link[link.before_id], plate_of_link[link.after_id])
                pairs[link.kind].add(pair)

        for after in self._wishes.of_kind(AfterChange):
            if after.project_id == row.id:
                order = {pair for pair in pairs[LinkKind.ORDER] if pair[1] != after.plate_id}
                order |= {(before, after.plate_id) for before in after.after_plate_ids}
                pairs[LinkKind.ORDER] = order
                # Without the order there is nothing to wait for either.
                pairs[LinkKind.FIT] = {
                    pair
                    for pair in pairs[LinkKind.FIT]
                    if pair[1] != after.plate_id or pair[0] in after.after_plate_ids
                }

        for check in self._wishes.of_kind(FitCheckChange):
            if check.project_id == row.id:
                waits = {pair for pair in pairs[LinkKind.FIT] if pair[0] != check.plate_id}
                waits |= {(check.plate_id, waiting) for waiting in check.waiting_plate_ids}
                pairs[LinkKind.FIT] = waits

        of_plate = _grouped(runs, lambda run: run.plate_id)

        for before, after_plate in sorted(pairs[LinkKind.ORDER]):
            self._book.order += [
                (first.run_id, second.run_id)
                for first in of_plate[before]
                for second in of_plate[after_plate]
                if first.stage in (Stage.OPEN, Stage.PRINTING) and second.is_open
            ]

        waiting_for: defaultdict[UUID, list[UUID]] = defaultdict(list)
        tests: dict[UUID, RunInBook] = {}

        for before, after_plate in sorted(pairs[LinkKind.FIT]):
            test = open_test(of_plate[before], self._fits)

            if test is not None:
                tests[test.run_id] = test
                waiting_for[test.run_id] += [
                    run.run_id for run in of_plate[after_plate] if run.is_open
                ]

        self._book.fit_checks += [
            FitCheck(run_id, tuple(waiting), can_be_checked=self._can_be_checked(tests[run_id]))
            for run_id, waiting in waiting_for.items()
            if waiting
        ]

    def _can_be_checked(self, test: RunInBook) -> bool:
        """A test that went wrong is only the open one while it has no second try."""
        if not self._went_wrong(test):
            return True

        if self._is_misfit(test.run_id):
            return False

        # Nothing more is needed of it, so the fit of a good piece can still be told.
        return test.attempt is not None and any(one.good for one in test.attempt.contents)

    def _fits(self, run: RunInBook) -> bool:
        answers = {answer.part_id: answer.answer for answer in self._answers[run.run_id]}

        # An answer that isn't saved yet says that it doesn't.
        return run.run_id not in self._misfits and print_fits(
            run.attempt, answers, self._book.part_of.get
        )

    # --- The rest ------------------------------------------------------------------------------

    def _add_loose_prints(self) -> None:
        """ "Just print it": prints that belong to no project."""
        for row in self._runs_of[None]:
            attempt = self._attempts.get(row.id)
            stage = self._stage_of(row.id, attempt)
            left_out = self._wishes.get(LeftOutChange, row.id)

            # Printed and confirmed: there is no project that keeps it in sight.
            if stage in (Stage.DONE, Stage.NOT_GOOD):
                continue

            run = RunInBook(
                run_id=row.id,
                project_id=None,
                plate_id=row.plate_id,
                copy_number=row.copy_number,
                try_number=row.try_number,
                is_demo=row.is_demo,
                stage=stage,
                attempt=attempt,
                retry_of_id=row.retry_of_id,
                is_left_out=stage is Stage.OPEN
                and (row.is_left_out if left_out is None else left_out.is_left_out),
                chosen_spools=tuple(read_spool(one) for one in row.chosen_spools),
            )

            if self._is_of_this_source(run):
                self._book.runs[run.run_id] = run

    def _add_first_project(self) -> None:
        for wish in self._queue.values():
            if (
                wish.promoted_at is not None
                and not wish.skipped
                and not wish.removed
                and wish.id in self._book.projects
                and any(run.project_id == wish.id for run in self._book.open_runs)
            ):
                self._book.first_project_id = wish.id
                return

        change = self._wishes.get(ProjectFirstChange)

        if change is not None and change.project_id in self._book.projects:
            self._book.first_project_id = change.project_id


# --- Parts and plates as they are wanted ----------------------------------------------------------


@dataclass(frozen=True)
class _WantedPart:
    part_id: UUID
    revision_id: UUID
    kind: PartKind
    pieces: int
    is_included: bool
    colours: tuple[tuple[str, str], ...] | None


@dataclass(frozen=True)
class _WantedPlate:
    link_id: UUID | None
    plate_id: UUID
    copies: int
    again: int = 0
    is_optional: bool = False
    overnight: str = "as_rules"
    filament_rules: tuple[dict[str, object], ...] = ()


class _Pieces:
    """Which pieces the project has or will get, to tell whether a print is needed again.

    Only pieces the owner called good count, and each for one project (``PieceRow``). A model with
    one part has no pieces to share between plates: every plate is wanted for itself.
    """

    def __init__(
        self,
        book: Book,
        project_id: UUID,
        parts: list[_WantedPart],
        answers: Iterable[ProjectRevisionRow],
        moved: Iterable[PieceRow],
    ) -> None:
        self._book = book
        self._has_several_parts = len(parts) > 1
        self._wanted = {part.part_id: part.pieces for part in parts if part.is_included}
        self._said = {one.revision_id: one.counts for one in answers if one.counts is not None}
        self._there: defaultdict[UUID, int] = defaultdict(int)
        # Pieces of prints outside this project.
        self._from_elsewhere: defaultdict[UUID, int] = defaultdict(int)
        self._given_away: defaultdict[tuple[UUID, UUID], int] = defaultdict(int)
        self._moved = list(moved)
        self._project_id = project_id
        self._own_attempts: set[UUID] = set()

        for piece in self._moved:
            if piece.project_id != project_id:
                self._given_away[piece.attempt_id, piece.revision_id] += 1

    def count(self, run: RunInBook) -> None:
        """Adds what this print gave, or will give when it goes well."""
        if run.attempt is None or run.stage in (Stage.PRINTING, Stage.TO_CONFIRM):
            plate = self._book.plates.get(run.plate_id)

            if run.attempt is not None:
                self._own_attempts.add(run.attempt.attempt_id)

            if plate is not None and not run.is_left_out:
                for content in plate.contents:
                    self._add(content.revision_id, content.copies)

            return

        self._own_attempts.add(run.attempt.attempt_id)

        for piece in run.attempt.contents:
            # Not counted yet after a good print: nobody said that one failed.
            is_good = run.attempt.owner_result == OwnerResult.GOOD
            good = piece.good if piece.good is not None else piece.copies if is_good else 0
            given_away = self._given_away[run.attempt.attempt_id, piece.revision_id]
            self._add(piece.revision_id, good - given_away)

    def _add(self, revision_id: UUID, pieces: int) -> None:
        part_id = self._book.part_of.get(revision_id)

        if part_id is not None and self._is_counting(revision_id):
            self._there[part_id] += pieces

    def _is_counting(self, revision_id: UUID) -> bool:
        """After a merge the answer about the revision that stays goes first, then its own."""
        kept = self._book.kept_as.get(revision_id, revision_id)

        return self._said.get(kept, self._said.get(revision_id, True))

    def are_missing(self, run: RunInBook, *, is_misfit: bool) -> bool:
        """Whether a print that went wrong leaves something to do."""
        assert run.attempt is not None  # noqa: S101 - it was printed
        contents = run.attempt.contents

        # A test that doesn't fit is printed again, whatever was good about it. Without its
        # contents only the whole plate can say what is missing.
        if is_misfit or not run.attempt.contents_known or not contents:
            return True

        if not self._has_several_parts and not any(content.good for content in contents):
            return True

        parts = {self._book.part_of.get(content.revision_id) for content in contents}

        return any(
            part_id is not None and self._there[part_id] < self._wanted.get(part_id, 0)
            for part_id in parts
        )

    def not_needed(self, open_runs: list[RunInBook]) -> set[UUID]:
        """Prints whose pieces came from somewhere else: printed before this project, or a spare
        of another one."""
        spare: defaultdict[UUID, int] = defaultdict(int)

        for piece in self._moved:
            part_id = self._book.part_of.get(piece.revision_id)
            is_ours = piece.project_id == self._project_id
            is_counting = self._is_counting(piece.revision_id)
            is_own_print = piece.attempt_id in self._own_attempts

            if part_id is not None and is_ours and is_counting and not is_own_print:
                spare[part_id] += 1

        dropped: set[UUID] = set()

        for run in open_runs if spare else ():
            plate = self._book.plates.get(run.plate_id)

            if plate is None or not plate.contents_known or not plate.contents:
                continue

            asked: defaultdict[UUID, int] = defaultdict(int)

            for content in plate.contents:
                part = self._book.part_of.get(content.revision_id)

                if part is not None:
                    asked[part] += content.copies

            if asked and all(spare[part] >= pieces for part, pieces in asked.items()):
                dropped.add(run.run_id)

                for part, pieces in asked.items():
                    spare[part] -= pieces

        return dropped


def _grouped[K, V](items: Iterable[V], key: Callable[[V], K]) -> defaultdict[K, list[V]]:
    groups: defaultdict[K, list[V]] = defaultdict(list)

    for item in items:
        groups[key(item)].append(item)

    return groups
