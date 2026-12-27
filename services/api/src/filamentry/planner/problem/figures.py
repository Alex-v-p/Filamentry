"""The filament and the print time of every planned print. Only current figures count.

``imports`` decides which figures those are. The one exception is the repeat after a fit check,
whose old figures keep its place and grams until the new slice is there (D5, board K7).
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.imports.contracts import (
    ChannelRequirement,
    EstimateState,
    FilamentChoice,
    PlanFigures,
    PlateRequirement,
    PrintChoice,
)
from filamentry.planner.plan_models import ApprovalRow
from filamentry.planner.problem.book import Book, RunInBook
from filamentry.planner.problem.wishes import Wishes
from filamentry.planner.schemas_draft import ApprovalChange
from filamentry.spools.contracts import SpoolStock

type _Filaments = tuple[FilamentChoice, ...] | None


@dataclass(frozen=True)
class ChannelFigures:
    channel: int
    material: str | None
    colour_name: str | None
    colour_hex: str | None
    grams: Decimal | None


@dataclass(frozen=True)
class RunFigures:
    """``estimate_id`` None: there are none that count, and ``state`` says why."""

    channels: tuple[ChannelFigures, ...]
    duration_s: int | None
    estimate_id: UUID | None
    state: EstimateState | None  # None: there are no figures at all
    is_placeholder: bool = False
    waste_missing: bool = False
    # Made for another revision than the one in use: it needs a new slice.
    holds_older_version: bool = False


class FiguresReader:
    def __init__(
        self, session: Session, book: Book, wishes: Wishes, stock: dict[UUID, SpoolStock]
    ) -> None:
        self._session = session
        self._book = book
        self._wishes = wishes
        self._stock = stock
        self._approvals = {
            (row.run_id, row.channel): row
            for row in session.scalars(
                select(ApprovalRow).where(ApprovalRow.run_id.in_(list(book.runs)))
            )
        }

    def read(self) -> dict[UUID, RunFigures]:
        """For every print that can be planned or is on the list."""
        asked: defaultdict[_Filaments, list[RunInBook]] = defaultdict(list)
        found: dict[UUID, RunFigures] = {}

        for run in self._book.runs.values():
            if run.is_open:
                asked[self._other_filaments(run)].append(run)

        for filaments, runs in asked.items():
            found |= self._figures_for(runs, filaments)

        return found

    def _other_filaments(self, run: RunInBook) -> _Filaments:
        """The filaments this print is made with, when those aren't the plate's own."""
        plate = self._book.plates.get(run.plate_id)

        if plate is None:
            return None

        own = {one.channel: one for one in used_channels(plate.channels, plate.total_grams)}

        # Without figures of its own the chosen spools say what it is printed with (D2).
        if plate.estimate_id is None and run.chosen_spools:
            spools = [self._stock.get(one.spool_id) for one in run.chosen_spools]

            return tuple(_filament_on(spool) for spool in spools if spool is not None) or None

        approved = {number: self._approved(run, number) for number in own}

        if not any(approved.values()):
            return None

        return tuple(
            approved[number] or FilamentChoice(one.material, one.colour_name)
            for number, one in own.items()
        )

    def _approved(self, run: RunInBook, channel: int) -> FilamentChoice | None:
        change = self._wishes.get(ApprovalChange, run.run_id, channel)

        if change is not None:
            return (
                FilamentChoice(change.material, change.colour_name) if change.is_approved else None
            )

        chosen = [one.approved for one in run.chosen_spools if one.channel == channel]

        if chosen and chosen[0] is not None:
            return chosen[0]

        row = self._approvals.get((run.run_id, channel))

        return None if row is None else FilamentChoice(row.material, row.colour_name)

    def _figures_for(self, runs: list[RunInBook], filaments: _Filaments) -> dict[UUID, RunFigures]:
        plate_ids = sorted({run.plate_id for run in runs if run.plate_id in self._book.plates})
        waiting = {run.plate_id for run in runs if run.waits_for_slice}
        figures = imports.figures_for_new_plan(
            self._session,
            plate_ids,
            filaments=None if filaments is None else dict.fromkeys(plate_ids, filaments),
            waiting_for_new_slice=waiting,
        )
        found: dict[UUID, RunFigures] = {}

        for run in runs:
            answer = figures.get(run.plate_id)

            if answer is None:
                found[run.run_id] = RunFigures((), None, None, None)
                continue

            plate = self._book.plates[run.plate_id]

            if isinstance(answer, PlanFigures):
                # Another print of the same plate can wait for a slice while this one doesn't.
                is_old = answer.is_placeholder and not run.waits_for_slice
                found[run.run_id] = (
                    _not_counting(plate, EstimateState.OLD)
                    if is_old
                    else replace(
                        _counting(answer),
                        is_placeholder=run.waits_for_slice,
                    )
                )
                continue

            older = self._older_revision(run, plate) if filaments is None else None
            found[run.run_id] = older or _not_counting(
                plate, answer.state if filaments is None else None
            )

        return found

    def _older_revision(self, run: RunInBook, plate: PlateRequirement) -> RunFigures | None:
        """ "Print revision 1 anyway": its figures, when they are current for that revision."""
        if run.project_id is None or not plate.holds_older_version:
            return None

        allowed = self._book.projects[run.project_id].older_revisions_allowed

        if not allowed:
            return None

        choice = PrintChoice(revision_ids=tuple(sorted(allowed)))
        current = {
            one.estimate_id
            for one in imports.compare_for(self._session, plate.plate_id, choice)
            if one.verdict.state is EstimateState.CURRENT
        }

        for one in imports.figure_sets(self._session, [plate.plate_id])[plate.plate_id]:
            if one.summary.estimate_id in current and one.summary.for_filaments is None:
                return RunFigures(
                    channels=used_channels(one.channels, one.total_grams),
                    duration_s=one.duration_s,
                    estimate_id=one.summary.estimate_id,
                    state=EstimateState.CURRENT,
                    waste_missing=one.colour_change_waste is not None,
                )

        return None


def used_channels(
    channels: Iterable[ChannelRequirement], total_grams: Decimal | None
) -> tuple[ChannelFigures, ...]:
    """Without those with a known 0 g. When only the total is known there is one filament, and that
    total is its amount."""
    used = [
        ChannelFigures(
            one.channel,
            one.material,
            imports.colour_name(one.colour_name, one.colour_hex),
            one.colour_hex,
            one.grams,
        )
        for one in channels
        if one.grams != 0
    ]

    if not used and total_grams is not None:
        return (ChannelFigures(1, None, None, None, total_grams),)

    if len(used) == 1 and used[0].grams is None:
        return (replace(used[0], grams=total_grams),)

    return tuple(used)


def _counting(figures: PlanFigures) -> RunFigures:
    return RunFigures(
        channels=used_channels(figures.channels, figures.total_grams),
        duration_s=figures.duration_s,
        estimate_id=figures.estimate_id,
        state=EstimateState.CURRENT,
        waste_missing=figures.colour_change_waste is not None,
    )


def _not_counting(plate: PlateRequirement, state: EstimateState | None) -> RunFigures:
    """The filaments are still worth naming; the grams and the time don't count."""
    return RunFigures(
        channels=tuple(
            replace(one, grams=None) for one in used_channels(plate.channels, plate.total_grams)
        ),
        duration_s=None,
        estimate_id=None,
        state=state,
        holds_older_version=plate.holds_older_version,
    )


def _filament_on(spool: SpoolStock) -> FilamentChoice:
    return FilamentChoice(spool.material, imports.colour_name(spool.colour_name, spool.colour_hex))
