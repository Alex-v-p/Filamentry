"""Which project every printed piece of a model counts for, worked out at every read.

A piece keeps the revision that its print was made with, also when that revision became one with
another (D10, "Merge and split"). ``ProjectStanding.kept`` says which one that is now.

A good piece counts for the project of its planned print, unless a ``PieceRow`` names a project:
that always wins. So a print that is linked late can't make a piece count twice. Only pieces that
the owner called good are here, and what nobody knows is never a 0.
"""

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.errors import NotFoundError
from filamentry.library import service as library
from filamentry.planner.models import ProjectRow, RunRow
from filamentry.planner.plan_models import PieceRow
from filamentry.printer import service as printer
from filamentry.printer.contracts import AttemptState, AttemptSummary


@dataclass(frozen=True)
class PieceKey:
    attempt_id: UUID
    revision_id: UUID
    number: int  # from 1, among the good copies of this revision in that print


@dataclass(frozen=True)
class LoosePrint:
    """A confirmed print of the model that no project planned."""

    ended_at: datetime | None
    simulated: bool


@dataclass
class CountedPieces:
    """The pieces of one model."""

    # The prints that a project planned, by the planned print.
    attempts: dict[UUID, AttemptSummary] = field(default_factory=dict)
    project_of_run: dict[UUID, UUID] = field(default_factory=dict)
    loose: dict[UUID, LoosePrint] = field(default_factory=dict)
    # How many good copies per print and revision.
    good: dict[tuple[UUID, UUID], int] = field(default_factory=dict)
    # Prints of which the owner said how they went.
    confirmed: set[UUID] = field(default_factory=set)
    # Good ones of which the parts, or how many were good, aren't known.
    unknown: set[UUID] = field(default_factory=set)
    _given_to: dict[PieceKey, UUID] = field(default_factory=dict)
    _planned_for: dict[UUID, UUID] = field(default_factory=dict)  # attempt to project

    @classmethod
    def read(cls, session: Session, model_id: UUID) -> CountedPieces:
        found = cls()
        found._read_planned(session, model_id)
        found._read_library(session, model_id)
        attempt_ids = {attempt_id for attempt_id, _ in found.good}
        found._given_to = {
            PieceKey(row.attempt_id, row.revision_id, row.piece_number): row.project_id
            for row in session.scalars(
                select(PieceRow)
                .where(PieceRow.attempt_id.in_(attempt_ids))
                .execution_options(populate_existing=True)
            )
        }

        return found

    def _read_planned(self, session: Session, model_id: UUID) -> None:
        rows = session.execute(
            select(RunRow.id, ProjectRow.id)
            .join(ProjectRow, ProjectRow.id == RunRow.project_id)
            .where(ProjectRow.model_id == model_id)
        )
        self.project_of_run = {row[0]: row[1] for row in rows}

        for attempt in printer.attempts_for_runs(session, sorted(self.project_of_run)):
            assert attempt.planned_run_id is not None  # noqa: S101 - found by its planned print
            self.attempts[attempt.planned_run_id] = attempt
            self._planned_for[attempt.attempt_id] = self.project_of_run[attempt.planned_run_id]

            for content in attempt.contents:
                if content.good is None:
                    continue

                self.confirmed.add(attempt.attempt_id)
                self.good[attempt.attempt_id, content.revision_id] = content.good

    def _read_library(self, session: Session, model_id: UUID) -> None:
        """The library hears of every print once the owner has said how it went."""
        try:
            model = library.model_context(session, model_id)
        except NotFoundError:
            # Deleted for good. What its projects printed is still known.
            return

        for part in model.parts:
            for revision in part.revisions:
                for fact in revision.prints:
                    self.confirmed.add(fact.attempt_id)
                    # Its own revision: the library lists it under the one that it became one with,
                    # and under that name a piece of a planned print would count twice.
                    key = (fact.attempt_id, fact.revision_id)

                    if fact.copies_good is not None:
                        self.good.setdefault(key, fact.copies_good)

                    if fact.attempt_id not in self._planned_for:
                        self.loose[fact.attempt_id] = LoosePrint(fact.finished_at, fact.simulated)

        self.confirmed |= {one.attempt_id for one in model.prints_with_unknown_contents}

        for attempt in self.attempts.values():
            is_good = (
                attempt.attempt_id in self.confirmed and attempt.state is AttemptState.SUCCEEDED
            )
            is_open = not attempt.contents_known or any(
                content.good is None for content in attempt.contents
            )

            if is_good and is_open:
                self.unknown.add(attempt.attempt_id)

    # --- Asking ---

    def project_of(self, key: PieceKey) -> UUID | None:
        """None: it counts nowhere, as a print from before the first project."""
        return self._given_to.get(key, self._planned_for.get(key.attempt_id))

    def is_given(self, key: PieceKey) -> bool:
        return key in self._given_to

    def pieces(self) -> Iterator[PieceKey]:
        for (attempt_id, revision_id), good in sorted(self.good.items()):
            for number in range(1, good + 1):
                yield PieceKey(attempt_id, revision_id, number)

    def of_project(self, project_id: UUID) -> list[PieceKey]:
        return [key for key in self.pieces() if self.project_of(key) == project_id]

    def free(self) -> list[PieceKey]:
        """Those of prints that no project planned, and that count for none."""
        return [
            key
            for key in self.pieces()
            if key.attempt_id in self.loose and self.project_of(key) is None
        ]

    def attempts_of(self, project_id: UUID) -> dict[UUID, AttemptSummary]:
        """By planned print."""
        return {
            run_id: attempt
            for run_id, attempt in self.attempts.items()
            if self.project_of_run[run_id] == project_id
        }

    def per_revision(self, project_id: UUID) -> dict[UUID, int]:
        counts: defaultdict[UUID, int] = defaultdict(int)

        for key in self.of_project(project_id):
            counts[key.revision_id] += 1

        return dict(counts)


def good_piece_rows(session: Session) -> list[PieceRow]:
    """The rows of pieces that are still good. For the calculation, instead of all rows.

    A piece that failed later keeps its row, so that it counts where it did when it is called good
    again. Until then it is no piece at all.
    """
    rows = session.scalars(
        select(PieceRow).order_by(PieceRow.id).execution_options(populate_existing=True)
    ).all()
    model_ids = session.scalars(
        select(ProjectRow.model_id)
        .where(ProjectRow.id.in_({row.project_id for row in rows}))
        .distinct()
    )
    good = {key for model_id in model_ids for key in CountedPieces.read(session, model_id).pieces()}

    return [
        row for row in rows if PieceKey(row.attempt_id, row.revision_id, row.piece_number) in good
    ]
