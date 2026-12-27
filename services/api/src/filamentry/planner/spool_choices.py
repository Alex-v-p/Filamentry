"""The spools that one or more planned prints could use."""

from collections.abc import Sequence
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.imports import service as imports
from filamentry.planner.accepting.extra_wanted import extra_wanted
from filamentry.planner.engine.reserve import reserve_grams
from filamentry.planner.explain.names import PlanNames
from filamentry.planner.explain.plan_views import not_stored, prints_on_spools
from filamentry.planner.plan_contracts import NewPlan, PlanBasis, PlanMadeWith, PlanRun, PlanTotals
from filamentry.planner.problem.book import RunInBook
from filamentry.planner.problem.build import PlanQuestion, ask, planner_now, reserve_policy
from filamentry.planner.problem.figures import ChannelFigures
from filamentry.planner.schemas_calculate import (
    SpoolChoicesView,
    SpoolChoiceVerdict,
    SpoolChoiceView,
    SpoolGroupView,
)
from filamentry.planner.schemas_draft import SpoolChange
from filamentry.planner.schemas_plan import SpoolView
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotKind, SpoolStock
from filamentry.spools.free_filament_types import HeldAs

_ZERO = Decimal(0)
# In this order: what fits, what falls short, then what needs more than a choice.
_ORDER = list(SpoolChoiceVerdict)


def spool_choices(session: Session, run_ids: Sequence[UUID]) -> SpoolChoicesView:
    """Several prints need one colour, and a spool that holds them together."""
    question = ask(session, planner_now(session))
    runs = [question.book.runs[run_id] for run_id in run_ids if run_id in question.book.runs]

    if len(runs) != len(set(run_ids)):
        raise NotFoundError("One of these plates isn't on your planning list any more.")

    return _Choices(session, question, runs).view()


class _Choices:
    def __init__(self, session: Session, question: PlanQuestion, runs: list[RunInBook]) -> None:
        self._question = question
        self._runs = runs
        self._run_ids = {run.run_id for run in runs}
        self._policy = reserve_policy(question.settings)
        self._stock = [
            stock for stock in question.spools.values() if stock.simulated == runs[0].is_demo
        ]
        self._free = spools.free_filament(session, [stock.spool_id for stock in self._stock])
        self._held = spools.reservations_for_runs(session, list(self._run_ids))
        self._extra = extra_wanted(session)
        self._in_use_by = prints_on_spools(session)
        self._slots = {
            place.spool_id: place.channel
            for place in question.slots.slots
            if place.slot_kind is SlotKind.FEEDER and place.spool_id is not None
        }
        self._names = PlanNames(session, _as_plan(question, runs))

    def view(self) -> SpoolChoicesView:
        groups = [self._group(channels) for channels in self._channels()]
        others = (
            sum(stock.simulated for stock in self._question.spools.values())
            if not self._runs[0].is_demo
            else 0
        )

        return SpoolChoicesView(
            plates=[plate for run in self._runs if (plate := self._names.plate_of(run.run_id))],
            groups=groups,
            none_holds_all=len(self._runs) > 1
            and not any(
                choice.verdict is SpoolChoiceVerdict.FITS
                for group in groups
                for choice in group.choices
            ),
            without_sample_spools=others,
        )

    def _channels(self) -> list[list[tuple[RunInBook, ChannelFigures]]]:
        """One group per colour of one plate; several plates together have one colour."""
        figures = self._question.figures

        if len(self._runs) == 1:
            [run] = self._runs
            found = figures.get(run.run_id)

            return [[(run, channel)] for channel in (() if found is None else found.channels)]

        together = [
            (run, channel)
            for run in self._runs
            if run.run_id in figures
            for channel in figures[run.run_id].channels
        ]
        filaments = {(one.material, one.colour_name) for _, one in together}

        if len(filaments) != 1 or len(together) != len(self._runs):
            raise ConflictError(
                "These plates don't have one colour together.", code="several_colours"
            )

        return [together]

    def _group(self, channels: list[tuple[RunInBook, ChannelFigures]]) -> SpoolGroupView:
        run, first = channels[0]
        figures = self._question.figures[run.run_id]
        amounts = [reserve_grams(one.grams, self._policy) for _, one in channels]
        known = [amount for amount in amounts if amount is not None]
        # One of them without grams: nobody knows what they need together.
        needed = sum(known, _ZERO) if len(known) == len(amounts) else None
        choices = [self._choice(stock, channels, needed) for stock in self._stock]
        choices.sort(
            key=lambda one: (
                not one.is_planned,
                _ORDER.index(one.verdict),
                -(one.free_g or _ZERO),
                one.spool.label,
            )
        )

        return SpoolGroupView(
            channel=first.channel,
            material=first.material,
            colour_name=first.colour_name,
            colour_hex=first.colour_hex,
            estimate_state=figures.state,
            choices=choices,
        )

    def _choice(
        self,
        stock: SpoolStock,
        channels: list[tuple[RunInBook, ChannelFigures]],
        needed: Decimal | None,
    ) -> SpoolChoiceView:
        free = self._free[stock.spool_id]
        first = channels[0][1]
        # What these plates hold here already is theirs to use again.
        own_g = self._held_here(stock.spool_id, channels)
        wanted_g = sum(
            (
                one.extra_g
                for one in self._extra
                if one.spool_id == stock.spool_id and one.run_id not in self._run_ids
            ),
            _ZERO,
        )
        amount = (
            None if free.new_plates_g is None else max(free.new_plates_g - wanted_g, _ZERO) + own_g
        )
        is_in_use = any(hold.held_as is HeldAs.WHOLE_SPOOL and hold.counts for hold in free.holds)
        # A plate stays on a spool in use when it asks no more than it holds there (D5).
        is_kept = is_in_use and needed is not None and own_g >= needed
        colour = imports.colour_name(stock.colour_name, stock.colour_hex)
        verdict = SpoolChoiceVerdict.FITS

        if not _same(stock.material, first.material):
            verdict = SpoolChoiceVerdict.OTHER_MATERIAL
        elif not _same(colour, first.colour_name):
            verdict = SpoolChoiceVerdict.OTHER_COLOUR
        elif is_in_use and not is_kept:
            verdict = SpoolChoiceVerdict.IN_USE
        elif amount is None:
            verdict = SpoolChoiceVerdict.NOT_WEIGHED
        elif needed is None or amount < needed:
            # Without grams nothing can be said to fit.
            verdict = SpoolChoiceVerdict.TOO_LITTLE

        is_short = verdict is SpoolChoiceVerdict.TOO_LITTLE
        fits = verdict is SpoolChoiceVerdict.FITS
        estimate = sum((one.grams or _ZERO for _, one in channels), _ZERO)

        return SpoolChoiceView(
            spool=SpoolView(
                spool_id=stock.spool_id,
                label=stock.label,
                code=stock.code,
                colour_hex=stock.colour_hex,
            ),
            material=stock.material,
            colour_name=colour,
            brand=stock.brand,
            family=stock.family,
            finish=stock.finish,
            slot=self._slots.get(stock.spool_id),
            is_planned=self._is_planned(stock.spool_id, channels),
            is_chosen=self._is_chosen(stock.spool_id, channels),
            verdict=verdict,
            free_g=None if free.free_unknown_until is not None else amount,
            free_unknown_until=free.free_unknown_until,
            needed_g=needed,
            short_g=(
                needed - amount if is_short and needed is not None and amount is not None else None
            ),
            left_after_g=(
                max(amount - estimate, _ZERO)
                if fits and amount is not None and free.free_unknown_until is None
                else None
            ),
            waste_missing=any(
                self._question.figures[run.run_id].waste_missing for run, _ in channels
            ),
            in_use_by=self._in_use_by.get(stock.spool_id) if is_in_use else None,
        )

    def _held_here(
        self, spool_id: UUID, channels: list[tuple[RunInBook, ChannelFigures]]
    ) -> Decimal:
        wanted = {(run.run_id, one.channel) for run, one in channels}

        return sum(
            (
                one.line.reserved_g
                for run_id, reservations in self._held.items()
                for one in reservations
                if one.state == "held"
                and one.line.spool_id == spool_id
                and (run_id, one.line.channel or 1) in wanted
            ),
            _ZERO,
        )

    def _is_planned(self, spool_id: UUID, channels: list[tuple[RunInBook, ChannelFigures]]) -> bool:
        accepted = self._question.accepted
        planned = {
            (run.run_id, line.channel): line.spool_id
            for run in (() if accepted is None else accepted.runs)
            for line in run.lines
        }

        return all(planned.get((run.run_id, one.channel)) == spool_id for run, one in channels)

    def _is_chosen(self, spool_id: UUID, channels: list[tuple[RunInBook, ChannelFigures]]) -> bool:
        def chosen_for(run: RunInBook, channel: int) -> UUID | None:
            change = self._question.wishes.get(SpoolChange, run.run_id, channel)

            if change is not None:
                return change.spool_id

            return next((s.spool_id for s in run.chosen_spools if s.channel == channel), None)

        return all(chosen_for(run, one.channel) == spool_id for run, one in channels)


def _same(one: str | None, other: str | None) -> bool:
    """An unknown value of the plate is filled in by the spool that is chosen (D2)."""
    if other is None:
        return True

    return one is not None and one.casefold() == other.casefold()


def _as_plan(question: PlanQuestion, runs: list[RunInBook]) -> NewPlan:
    """Only to name these plates like everywhere else."""
    return not_stored(
        NewPlan(
            causes=(),
            basis=PlanBasis("", {}),
            made_with=PlanMadeWith(question.settings_version, question.settings),
            totals=PlanTotals(0, 0, _ZERO),
            runs=tuple(
                PlanRun(
                    run_id=run.run_id,
                    plate_id=run.plate_id,
                    project_id=run.project_id,
                    copy_number=run.copy_number,
                    try_number=run.try_number,
                    is_demo=run.is_demo,
                    place=None,
                )
                for run in question.book.runs.values()
            ),
            is_proven=False,
            is_demo=False,
            draft_version=0,
        ),
        question.accepted,
        question.now,
    )
