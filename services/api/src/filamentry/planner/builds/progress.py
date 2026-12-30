"""How far a project is, worked out at every read (docs/design/D10-data.md, "Derived")."""

from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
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
from filamentry.planner.models import ProjectPartRow, ProjectPlateRow, ProjectRow, QueueRow, RunRow
from filamentry.planner.plan_contracts import (
    BuildProgress,
    GoodPrint,
    PartProgress,
    RevisionQuestion,
)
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
    return standings_of(session, [project])[project.id]


def standings_of(session: Session, projects: Sequence[ProjectRow]) -> dict[UUID, ProjectStanding]:
    """The number of queries doesn't grow with the number of projects."""
    counted = CountedPieces.read_all(session, {one.model_id for one in projects})
    known = KnownOfProjects(session, projects, counted.values())

    return {one.id: ProjectStanding(session, one, counted[one.model_id], known) for one in projects}


@dataclass
class _PartCount:
    failed_later: bool = False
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


class KnownOfProjects:
    """What the standings of some projects are made from, read once for all of them."""

    def __init__(
        self,
        session: Session,
        projects: Collection[ProjectRow],
        counted: Iterable[CountedPieces],
    ) -> None:
        project_ids = {one.id for one in projects}
        model_ids = sorted({one.model_id for one in projects})
        self.wishes = {
            row.id: row
            for row in session.scalars(select(QueueRow).where(QueueRow.id.in_(project_ids)))
        }
        self.parts = _rows(session, ProjectPartRow, project_ids, ProjectPartRow.part_id)
        self.plates = _rows(session, ProjectPlateRow, project_ids, ProjectPlateRow.position)
        self.answers = _rows(session, ProjectRevisionRow, project_ids, ProjectRevisionRow.id)
        self.runs = _rows(session, RunRow, project_ids, RunRow.copy_number, RunRow.try_number)
        plate_ids = {row.plate_id for of_project in self.plates.values() for row in of_project}
        self.contents = imports.plate_requirements(session, sorted(plate_ids))
        self.planned = runs_in_accepted_plan(session)
        revisions = library.every_revision_of_models(session, model_ids)
        self.kept = {revision_id: name.shown_id for revision_id, name in revisions.items()}
        self.labels = {revision_id: name.label for revision_id, name in revisions.items()}
        self.part_names = {
            part.part_id: part.name
            for of_model in library.parts_of_models(session, model_ids).values()
            for part in of_model
        }
        self.part_of = {
            revision_id: ref.part_id
            for revision_id, ref in library.revision_refs(
                session, sorted(self._revisions(counted))
            ).items()
        }

    def _revisions(self, counted: Iterable[CountedPieces]) -> set[UUID]:
        found = {one.revision_id for plate in self.contents.values() for one in plate.contents}

        for of_model in counted:
            found |= {revision_id for _, revision_id in of_model.good}
            found |= {
                content.revision_id
                for attempt in of_model.attempts.values()
                for content in attempt.contents
            }

        return found


class ProjectStanding:
    """One project with its parts, its answers about revisions, and the pieces that count."""

    def __init__(
        self,
        session: Session,
        project: ProjectRow,
        counted: CountedPieces,
        known: KnownOfProjects | None = None,
    ) -> None:
        """``known``: read before for this project and others. None: read here."""
        known = known or KnownOfProjects(session, [project], [counted])
        self.project = project
        self.counted = counted
        self.wish = known.wishes.get(project.id)
        self.parts: Sequence[ProjectPartRow] = known.parts[project.id]
        self.plates: Sequence[ProjectPlateRow] = known.plates[project.id]
        self.answers = {row.revision_id: row for row in known.answers[project.id]}
        self.runs: Sequence[RunRow] = known.runs[project.id]
        self.attempts = counted.attempts_of(project.id)
        self.contents: Mapping[UUID, PlateRequirement] = {
            row.plate_id: known.contents[row.plate_id]
            for row in self.plates
            if row.plate_id in known.contents
        }
        self._planned = known.planned
        self._kept = known.kept
        self._labels = known.labels
        # A part that the library doesn't have any more is still known by the project's own copy.
        self._part_of = {part.revision_id: part.part_id for part in self.parts} | known.part_of
        self.names: dict[UUID, str | None] = known.part_names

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
        included = {part.part_id for part in self.parts if part.is_included}
        needed = [
            part
            for part in parts
            if part.kind == PartKind.NEEDED and (not self.wish or part.part_id in included)
        ]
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

        if self.wish:
            # An uncovered requirement cannot be satisfied by finishing the scheduled subset.
            if self.wish.plate_id:
                expected: Counter[UUID] = Counter()
                for copy in self.copies():
                    for revision, number in self._contents_of(copy) or []:
                        expected[revision] += number
                ready = self.counted.per_revision(self.project.id)
                is_complete = (
                    bool(expected)
                    and not has_open_copies
                    and all(ready.get(key, 0) >= number for key, number in expected.items())
                )
            elif self.wish.part_id or self.wish.revision_id:
                chosen = [part for part in parts if part.part_id in included]
                is_complete = bool(chosen) and all(part.still_to_do == 0 for part in chosen)
            if self.wish.missing or self.wish.reason or unknown:
                is_complete = False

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
            good_prints=self._good_prints(),
        )

    def _good_prints(self) -> tuple[GoodPrint, ...]:
        pieces = Counter(
            (key.attempt_id, key.revision_id) for key in self.counted.of_project(self.project.id)
        )

        return tuple(GoodPrint(*print_, pieces=number) for print_, number in pieces.items())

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
            failed_later=count.failed_later,
        )

    def _count_parts(self) -> defaultdict[UUID, _PartCount]:
        counts: defaultdict[UUID, _PartCount] = defaultdict(_PartCount)

        for part_id, ready in self.ready().items():
            counts[part_id].ready = ready

        for revision_id in self.counted.failed_later.get(self.project.id, set()):
            if (part := self.part_of(revision_id)) is not None:
                counts[part.part_id].failed_later = True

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


def _rows[Row](
    session: Session, row: type[Row], project_ids: Collection[UUID], *order: object
) -> defaultdict[UUID, list[Row]]:
    """By project, each in this order."""
    found: defaultdict[UUID, list[Row]] = defaultdict(list)

    for one in session.scalars(
        select(row)
        .where(row.project_id.in_(project_ids))  # type: ignore[attr-defined]
        .order_by(*order)  # type: ignore[arg-type]
        .execution_options(populate_existing=True)
    ):
        found[one.project_id].append(one)  # type: ignore[attr-defined]

    return found
