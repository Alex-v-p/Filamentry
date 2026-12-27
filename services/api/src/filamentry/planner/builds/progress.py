"""How far a project is, worked out at every read (docs/design/D10-data.md, "Derived")."""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import case, select
from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.imports.contracts import PlateRequirement
from filamentry.library import service as library
from filamentry.library.contracts import PartKind
from filamentry.planner.builds.counted import CountedPieces
from filamentry.planner.builds.stored import OPEN, find_project, runs_in_accepted_plan
from filamentry.planner.models import ProjectPartRow, ProjectPlateRow, ProjectRow, RunRow
from filamentry.planner.plan_contracts import BuildProgress, PartProgress, RevisionQuestion
from filamentry.planner.plan_models import ProjectRevisionRow
from filamentry.printer.contracts import AttemptState


def progress(
    session: Session, model_id: UUID, project_id: UUID | None = None
) -> tuple[BuildProgress, ...]:
    """The projects of the model, open ones first and then newest first, or only this one."""
    query = select(ProjectRow).where(ProjectRow.model_id == model_id)

    if project_id is not None:
        query = query.where(ProjectRow.id == project_id)

    rows = session.scalars(
        query.order_by(
            case((ProjectRow.state == OPEN, 0), else_=1),
            ProjectRow.created_at.desc(),
            ProjectRow.id.desc(),
        )
    ).all()
    counted = CountedPieces.read(session, model_id)

    return tuple(ProjectStanding(session, row, counted).progress() for row in rows)


def progress_of(session: Session, project_id: UUID) -> BuildProgress:
    project = find_project(session, project_id)

    return standing_of(session, project).progress()


def standing_of(session: Session, project: ProjectRow) -> ProjectStanding:
    return ProjectStanding(session, project, CountedPieces.read(session, project.model_id))


@dataclass
class _PartCount:
    ready: int = 0
    printing: int = 0
    to_confirm: int = 0
    planned: int = 0


@dataclass(frozen=True)
class _CopyOfPlate:
    """One copy of a plate, with all its tries."""

    plate_id: UUID
    runs: tuple[RunRow, ...]
    is_optional: bool


class ProjectStanding:
    """One project with its parts, its answers about revisions, and the pieces that count."""

    def __init__(self, session: Session, project: ProjectRow, counted: CountedPieces) -> None:
        self.project = project
        self.counted = counted
        self.parts = _rows(session, ProjectPartRow, project.id, ProjectPartRow.part_id)
        self.plates = _rows(session, ProjectPlateRow, project.id, ProjectPlateRow.position)
        self.answers = {
            row.revision_id: row
            for row in _rows(session, ProjectRevisionRow, project.id, ProjectRevisionRow.id)
        }
        self.runs = _rows(session, RunRow, project.id, RunRow.copy_number, RunRow.try_number)
        self.attempts = counted.attempts_of(project.id)
        self.contents: Mapping[UUID, PlateRequirement] = imports.plate_requirements(
            session, [row.plate_id for row in self.plates]
        )
        self._planned = runs_in_accepted_plan(session)
        self._part_of = self._find_parts(session)
        revisions = library.every_revision_of(session, project.model_id)
        self._kept = {revision_id: name.shown_id for revision_id, name in revisions.items()}
        self._labels = {revision_id: name.label for revision_id, name in revisions.items()}
        self.names: dict[UUID, str | None] = {
            part.part_id: part.name
            for part in library.parts_of_models(session, [project.model_id]).get(
                project.model_id, []
            )
        }

    def _find_parts(self, session: Session) -> dict[UUID, UUID]:
        revision_ids = {revision_id for _, revision_id in self.counted.good}
        revision_ids |= {
            content.revision_id for plate in self.contents.values() for content in plate.contents
        }
        revision_ids |= {
            content.revision_id for one in self.attempts.values() for content in one.contents
        }
        refs = library.revision_refs(session, sorted(revision_ids))
        own = {part.revision_id: part.part_id for part in self.parts}

        # A part that the library doesn't have any more is still known by the project's own copy.
        return own | {revision_id: ref.part_id for revision_id, ref in refs.items()}

    # --- Parts ---

    @property
    def has_several_parts(self) -> bool:
        return len(self.parts) > 1

    def part_of(self, revision_id: UUID) -> ProjectPartRow | None:
        part_id = self._part_of.get(revision_id)

        return next((part for part in self.parts if part.part_id == part_id), None)

    def kept(self, revision_id: UUID) -> UUID:
        """The revision that this one became one with when parts were merged, else itself."""
        return self._kept.get(revision_id, revision_id)

    def counts(self, revision_id: UUID) -> bool:
        """Whether good pieces of this revision count in this project.

        Without an answer only those of the revision that it is made with do. Nothing is said about
        the others: whether they are printed again is the owner's choice. After a merge the answer
        of the revision that stays goes first, then its own (D10).
        """
        kept = self.kept(revision_id)

        for one in (kept, revision_id):
            answer = self.answers.get(one)

            if answer is not None and answer.counts is not None:
                return answer.counts

        part = self.part_of(revision_id)

        return part is not None and self.kept(part.revision_id) == kept

    def revision_questions(self) -> tuple[RevisionQuestion, ...]:
        """One per revision, so that the owner answers once for all its prints."""
        if self.project.state != OPEN:
            return ()

        pieces: defaultdict[UUID, int] = defaultdict(int)

        for revision_id, good in self.counted.per_revision(self.project.id).items():
            if not self.counts(revision_id) and not self._is_answered(revision_id):
                pieces[self.kept(revision_id)] += good

        questions = []

        for revision_id, good in pieces.items():
            part = self.part_of(revision_id)

            if part is None or revision_id not in self._labels or good == 0:
                continue

            questions.append(
                RevisionQuestion(
                    revision_id=revision_id,
                    part_id=part.part_id,
                    part_name=self.names.get(part.part_id),
                    revision_label=self._labels[revision_id],
                    in_use_label=self._labels.get(part.revision_id, ""),
                    pieces=good,
                )
            )

        return tuple(sorted(questions, key=lambda one: (one.part_name or "", one.revision_label)))

    def _is_answered(self, revision_id: UUID) -> bool:
        answers = (self.answers.get(one) for one in (self.kept(revision_id), revision_id))

        return any(answer is not None and answer.counts is not None for answer in answers)

    def needed(self, part: ProjectPartRow) -> int:
        """A test print is needed once, however many models are made."""
        if self.has_several_parts:
            return part.needed * (1 if part.kind == PartKind.TEST else self.project.sets)

        return self._pieces_on_wanted_plates(part) or part.needed * self.project.sets

    def _pieces_on_wanted_plates(self, part: ProjectPartRow) -> int:
        """The owner chose the plates of a model with one part, so each is wanted for itself.
        0: nobody knows what is on one of them.

        What is confirmed counts with what was on that print, so a plate that is changed later
        never changes a finished project.
        """
        total = 0

        for copy in self.copies():
            contents = self._contents_of(copy)

            if copy.is_optional:
                continue

            if contents is None:
                return 0

            total += sum(
                copies
                for revision_id, copies in contents
                if self._part_of.get(revision_id) == part.part_id
            )

        return total

    def _contents_of(self, copy: _CopyOfPlate) -> list[tuple[UUID, int]] | None:
        """Revisions and copies: of its last confirmed print, else of the plate. None: unknown."""
        for run in reversed(copy.runs):
            attempt = self.attempts.get(run.id)

            if attempt is not None and attempt.attempt_id in self.counted.confirmed:
                known = [(one.revision_id, one.copies) for one in attempt.contents]

                return known if attempt.contents_known else None

        plate = self.contents.get(copy.plate_id)

        if plate is None or not plate.contents_known:
            return None

        return [(one.revision_id, one.copies) for one in plate.contents]

    def ready(self) -> dict[UUID, int]:
        """Good pieces that count, by part. More than needed are spares."""
        found: defaultdict[UUID, int] = defaultdict(int)

        for revision_id, good in self.counted.per_revision(self.project.id).items():
            part = self.part_of(revision_id)

            if part is not None and self.counts(revision_id):
                found[part.part_id] += good

        return dict(found)

    def spares(self) -> dict[UUID, int]:
        ready = self.ready()

        return {
            part.part_id: max(ready.get(part.part_id, 0) - self.needed(part), 0)
            for part in self.parts
        }

    def missing(self) -> dict[UUID, int]:
        ready = self.ready()

        return {
            part.part_id: max(self.needed(part) - ready.get(part.part_id, 0), 0)
            for part in self.parts
        }

    # --- Plates ---

    def copies(self) -> list[_CopyOfPlate]:
        """Every wanted copy, with those that started first where there are more prints."""
        found: list[_CopyOfPlate] = []

        for row in self.plates:
            if row.is_removed:
                continue

            by_copy: defaultdict[int, list[RunRow]] = defaultdict(list)

            for run in self.runs:
                if run.plate_id == row.plate_id:
                    by_copy[run.copy_number].append(run)

            tries = sorted(
                by_copy.values(),
                key=lambda runs: (not self._has_started(runs), runs[0].copy_number),
            )
            started = sum(self._has_started(runs) for runs in tries)
            wanted = max(row.copies, started)
            kept = [tuple(runs) for runs in tries[:wanted]]
            kept += [()] * (wanted - len(kept))
            found += [_CopyOfPlate(row.plate_id, runs, row.is_optional) for runs in kept]

        return found

    def _has_started(self, runs: Iterable[RunRow]) -> bool:
        return any(run.id in self.attempts for run in runs)

    def is_done(self, runs: Iterable[RunRow]) -> bool:
        """Printed, with at least one good piece that still counts here or elsewhere. A good print
        of which the contents aren't known is done too: it isn't printed again for that."""
        for run in runs:
            attempt = self.attempts.get(run.id)

            if attempt is None or attempt.attempt_id not in self.counted.confirmed:
                continue

            if attempt.attempt_id in self.counted.unknown:
                return True

            if any(
                (content.good or 0) > 0 and self.counts(content.revision_id)
                for content in attempt.contents
            ):
                return True

        return False

    def progress(self) -> BuildProgress:
        counts = self._count_parts()
        parts = tuple(self._part_progress(part, counts[part.part_id]) for part in self.parts)
        needed = [part for part in parts if part.kind == PartKind.NEEDED]
        done, total, has_open_copies = self._count_plates()
        unknown = {
            attempt.attempt_id
            for attempt in self.attempts.values()
            if attempt.attempt_id in self.counted.unknown
        }

        if self.has_several_parts:
            is_complete = bool(needed) and all(part.still_to_do == 0 for part in needed)
        else:
            # What nobody knows about a good print doesn't keep the project open.
            is_complete = (
                done > 0
                and not has_open_copies
                and (bool(unknown) or all(part.still_to_do == 0 for part in parts))
            )

        return BuildProgress(
            project_id=self.project.id,
            pieces_ready=sum(part.ready for part in needed),
            pieces_needed=sum(part.needed for part in needed),
            plates_unknown=len(unknown),
            plates_done=done,
            plates_total=total,
            is_complete=is_complete,
            parts=parts,
            revision_questions=self.revision_questions(),
        )

    def _part_progress(self, part: ProjectPartRow, count: _PartCount) -> PartProgress:
        needed = self.needed(part)

        return PartProgress(
            part_id=part.part_id,
            name=self.names.get(part.part_id),
            kind=part.kind,
            needed=needed,
            ready=min(count.ready, needed),
            printing=count.printing,
            to_confirm=count.to_confirm,
            planned=count.planned,
            still_to_do=max(needed - count.ready, 0),
            spare=max(count.ready - needed, 0),
        )

    def _count_parts(self) -> defaultdict[UUID, _PartCount]:
        counts: defaultdict[UUID, _PartCount] = defaultdict(_PartCount)

        for part_id, ready in self.ready().items():
            counts[part_id].ready = ready

        for run in self.runs:
            attempt = self.attempts.get(run.id)

            if attempt is None:
                plate = self.contents.get(run.plate_id)

                if run.id in self._planned and plate is not None:
                    for one in plate.contents:
                        self._add(counts, one.revision_id, planned=one.copies)

                continue

            if attempt.attempt_id in self.counted.confirmed:
                continue

            is_printing = attempt.state is AttemptState.RUNNING

            for content in attempt.contents:
                # A print whose pieces won't count gives the part nothing to wait for.
                if not self.counts(content.revision_id):
                    continue

                if is_printing:
                    self._add(counts, content.revision_id, printing=content.copies)
                else:
                    self._add(counts, content.revision_id, to_confirm=content.copies)

        return counts

    def _add(
        self,
        counts: defaultdict[UUID, _PartCount],
        revision_id: UUID,
        *,
        printing: int = 0,
        to_confirm: int = 0,
        planned: int = 0,
    ) -> None:
        part = self.part_of(revision_id)

        if part is not None:
            count = counts[part.part_id]
            count.printing += printing
            count.to_confirm += to_confirm
            count.planned += planned

    def _count_plates(self) -> tuple[int, int, bool]:
        """Done, the total, and whether a needed copy is still to print, left out ones too.

        The total is what is done plus what is still planned or needed: a copy whose pieces are all
        there already isn't in it.
        """
        done = total = 0
        has_open_copies = False
        missing = self.missing()

        for copy in self.copies():
            if self.is_done(copy.runs):
                done += 1
                total += 1
                continue

            is_planned = any(
                run.id in self._planned and run.id not in self.attempts for run in copy.runs
            )

            if copy.is_optional and not is_planned:
                continue

            if not self._still_gives(copy, missing) and not is_planned:
                continue

            has_open_copies = has_open_copies or not copy.is_optional
            is_left_out = bool(copy.runs) and copy.runs[-1].is_left_out
            total += not is_left_out

        return done, total, has_open_copies

    def _still_gives(self, copy: _CopyOfPlate, missing: dict[UUID, int]) -> bool:
        """Whether this copy has a piece that is still to do. It takes those off ``missing``."""
        plate = self.contents.get(copy.plate_id)

        if not self.has_several_parts or plate is None or not plate.contents_known:
            return True

        is_wanted = False

        for content in plate.contents:
            part_id = self._part_of.get(content.revision_id)

            if part_id is not None and missing.get(part_id, 0) > 0:
                is_wanted = True
                missing[part_id] = max(missing[part_id] - content.copies, 0)

        return is_wanted


def _rows[Row](session: Session, row: type[Row], project_id: UUID, *order: object) -> Sequence[Row]:
    return session.scalars(
        select(row)
        .where(row.project_id == project_id)  # type: ignore[attr-defined]
        .order_by(*order)  # type: ignore[arg-type]
        .execution_options(populate_existing=True)
    ).all()
