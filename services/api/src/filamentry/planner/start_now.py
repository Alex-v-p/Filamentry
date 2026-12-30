"""What can start now, and what that does to the accepted plan."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.clock import local_timezone
from filamentry.core.errors import ConflictError
from filamentry.imports import service as imports
from filamentry.imports.contracts import (
    EstimateState,
    PlanFigures,
    PlateQuery,
    PlateRequirement,
)
from filamentry.library import service as library
from filamentry.planner.accepting.extra_wanted import extra_wanted
from filamentry.planner.engine.calendar import Calendar, to_instant, to_seconds
from filamentry.planner.engine.reserve import reserve_grams
from filamentry.planner.explain.plan_views import prints_on_spools
from filamentry.planner.follow.forecast import forecast
from filamentry.planner.plan_contracts import CalculationOutcome, ExtraPrint, PlanRun
from filamentry.planner.problem.book import RunInBook
from filamentry.planner.problem.build import (
    PlanQuestion,
    ask,
    planner_now,
    reserve_policy,
)
from filamentry.planner.problem.figures import ChannelFigures, RunFigures, used_channels
from filamentry.planner.problem.room import held_by, room_for
from filamentry.planner.schemas_calculate import (
    CannotStartView,
    CanStartView,
    NotNow,
    StartEffect,
    StartNowRow,
    StartNowView,
)
from filamentry.planner.schemas_plan import SpoolInPlan, TimesView
from filamentry.printer.contracts import SourceKind
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotKind, SpoolStock
from filamentry.spools.free_filament_types import FreeFilament, HeldAs

_ZERO = Decimal(0)
_DAYS_TO_LOOK = 60
_EFFECT_ORDER = {
    StartEffect.NEXT_IN_PLAN: 0,
    StartEffect.NO_EFFECT: 1,
    StartEffect.DELAYS_PLAN: 2,
    StartEffect.NO_PLAN: 3,
}
_REASON_OF_STATE = {
    EstimateState.OLD: NotNow.OLD_ESTIMATE,
    EstimateState.COULDNT_COMPARE: NotNow.OLD_ESTIMATE,
    EstimateState.NOT_CONFIRMED: NotNow.NOT_CONFIRMED,
}


def what_can_start(session: Session, back_at: time | None, *, limit: int) -> StartNowView:
    """``back_at`` is a local time; before now means tomorrow. None: today's end of the swap hours.
    The delay of the plan comes from ``follow.forecast``, with the order kept."""
    question = ask(session, planner_now(session))

    if question.why_not is CalculationOutcome.NO_HOURS:
        raise ConflictError("Set your swap hours first.", code=CalculationOutcome.NO_HOURS)

    return _StartNow(session, question, back_at).view(limit)


@dataclass(frozen=True)
class _Candidate:
    """A print that could start: one of a project, or a plate of a model in the library."""

    plate: PlateRequirement
    figures: RunFigures
    is_demo: bool
    model_name: str | None
    run: RunInBook | None = None
    planned: PlanRun | None = None  # as it is in the accepted plan


@dataclass(frozen=True)
class _Filament:
    """Where the filament comes from, or why it can't."""

    spools: tuple[UUID, ...] = ()
    left_g: Decimal | None = None  # on the spool that it leaves with the least
    reason: NotNow | None = None
    spool_id: UUID | None = None
    short_g: Decimal | None = None


class _StartNow:
    def __init__(self, session: Session, question: PlanQuestion, back_at: time | None) -> None:
        self._session = session
        self._question = question
        self._now = question.now
        self._calendar = Calendar(
            question.problem.hours, _local(question.now).date(), _DAYS_TO_LOOK
        )
        self._back_at = self._when_back(back_at)
        self._policy = reserve_policy(question.settings)
        self._free = spools.free_filament(session, list(question.spools))
        self._loaded = self._in_slots()
        self._extra = {
            (one.run_id, one.channel, one.spool_id): one.extra_g for one in extra_wanted(session)
        }
        self._in_use_by = prints_on_spools(session)

    def _when_back(self, back_at: time | None) -> datetime:
        local_now = _local(self._now)

        if back_at is None:
            return self._end_of_swap_hours()

        moment = datetime.combine(local_now.date(), back_at, local_now.tzinfo)

        return moment if moment > local_now else moment + timedelta(days=1)

    def _end_of_swap_hours(self) -> datetime:
        """Of today; when those are over, of the next day that has any."""
        now = to_seconds(self._now)
        coming = [window for window in self._calendar.windows if window.end > now]

        if not coming:
            return self._now

        first_day = _local(to_instant(coming[0].end)).date()
        of_day = [one.end for one in coming if _local(to_instant(one.end)).date() == first_day]

        return to_instant(max(of_day))

    def _in_slots(self) -> set[UUID]:
        return {
            place.spool_id
            for place in self._question.slots.slots
            if place.slot_kind is SlotKind.FEEDER and place.spool_id is not None
        }

    # --- The two lists -------------------------------------------------------------------------

    def view(self, limit: int) -> StartNowView:
        without_samples = (
            sum(stock.simulated for stock in self._question.spools.values())
            if self._question.source.kind is not SourceKind.DEMO
            else 0
        )
        free_at = self._question.bed.free_from(self._now)

        if free_at is None:
            return StartNowView(
                end_is_unknown=True,
                free_at=None,
                first_start_at=None,
                back_at=self._back_at,
                fits=[],
                fits_total=0,
                does_not_fit=[],
                does_not_fit_total=0,
                without_sample_spools=without_samples,
            )

        fits: list[CanStartView] = []
        others: list[CannotStartView] = []
        self._delays: dict[int, _Delay | None] = {}

        for candidate in self._candidates():
            found = self._look_at(candidate, free_at)

            if isinstance(found, CanStartView):
                fits.append(found)
            else:
                others.append(found)

        fits.sort(
            key=lambda one: (
                _EFFECT_ORDER[one.effect],
                one.delays_plan_s or 0,
                one.name or "",
                str(one.run_id or one.plate_id),
            )
        )
        others.sort(
            key=lambda one: (one.run_id is None, one.name or "", str(one.run_id or one.plate_id))
        )

        return StartNowView(
            end_is_unknown=False,
            free_at=free_at,
            first_start_at=self._start_of(free_at, 0),
            back_at=self._back_at,
            fits=fits[:limit],
            fits_total=len(fits),
            does_not_fit=others[:limit],
            does_not_fit_total=len(others),
            without_sample_spools=without_samples,
        )

    def _start_of(self, free_at: datetime, duration_s: int) -> datetime | None:
        """When the printer is free, plus one swap inside the swap hours."""
        start = self._calendar.first_start(
            self._calendar.attended,
            ready=to_seconds(free_at),
            lead=self._question.settings.swap_time_s,
            duration=duration_s,
        )

        return None if start is None else to_instant(start)

    # --- What there is -------------------------------------------------------------------------

    def _candidates(self) -> list[_Candidate]:
        book = self._question.book
        accepted = self._question.accepted
        planned = {run.run_id: run for run in (accepted.runs if accepted else ())}
        found: list[_Candidate] = []
        # Of the copies of a plate that are still to be printed, the first one says it all.
        seen: set[tuple[UUID | None, UUID]] = set()

        for run in sorted(
            book.runs.values(),
            key=lambda one: (_place_of(planned.get(one.run_id)), one.copy_number, one.try_number),
        ):
            plate = book.plates.get(run.plate_id)

            if not run.is_open or plate is None or (run.project_id, run.plate_id) in seen:
                continue

            seen.add((run.project_id, run.plate_id))
            project = None if run.project_id is None else book.projects[run.project_id]
            found.append(
                _Candidate(
                    plate=plate,
                    figures=self._question.figures[run.run_id],
                    is_demo=run.is_demo,
                    model_name=None if project is None else project.name,
                    run=run,
                    planned=planned.get(run.run_id),
                )
            )

        return found + self._from_library({plate_id for _, plate_id in seen})

    def _from_library(self, on_the_list: set[UUID]) -> list[_Candidate]:
        """Every plate of a model that isn't on the planning list already."""
        every = imports.find_plates(self._session, PlateQuery())
        plates = [
            plate
            for plate in (*every.matching, *every.missing_estimate)
            if plate.plate_id not in on_the_list
        ]
        models = {
            model.id: model
            for model in library.model_summaries(
                self._session, sorted({plate.model_id for plate in plates})
            )
        }
        figures = imports.figures_for_new_plan(self._session, [plate.plate_id for plate in plates])
        found: list[_Candidate] = []

        for plate in plates:
            model = models.get(plate.model_id)

            if model is None or model.archived_at is not None:
                continue

            answer = figures[plate.plate_id]
            counts = isinstance(answer, PlanFigures)
            found.append(
                _Candidate(
                    plate=plate,
                    figures=RunFigures(
                        channels=used_channels(
                            answer.channels if isinstance(answer, PlanFigures) else plate.channels,
                            answer.total_grams
                            if isinstance(answer, PlanFigures)
                            else plate.total_grams,
                        ),
                        duration_s=answer.duration_s if isinstance(answer, PlanFigures) else None,
                        estimate_id=(
                            answer.estimate_id if isinstance(answer, PlanFigures) else None
                        ),
                        state=(
                            EstimateState.CURRENT
                            if isinstance(answer, PlanFigures)
                            else answer.state
                        ),
                        waste_missing=counts and plate.colour_change_waste is not None,
                    ),
                    # As when it is added to the plan (D5, "Sample data beside your own").
                    is_demo=model.is_demo and self._question.source.kind is SourceKind.DEMO,
                    model_name=model.name,
                )
            )

        return found

    # --- One of them ---------------------------------------------------------------------------

    def _look_at(self, candidate: _Candidate, free_at: datetime) -> CanStartView | CannotStartView:
        figures = candidate.figures
        duration_s = figures.duration_s
        starts_at = self._start_of(free_at, duration_s or 0)
        ends_at = (
            None
            if starts_at is None or duration_s is None
            else starts_at + timedelta(seconds=duration_s)
        )
        filament = self._filament_for(candidate)
        reason = self._why_not(candidate, filament)
        row = self._row(candidate, filament)

        if reason is None and (ends_at is None or ends_at > self._back_at):
            reason = NotNow.TOO_LONG

        if reason is not None or starts_at is None or ends_at is None or duration_s is None:
            stock = None if filament.spool_id is None else self._spool(filament.spool_id)
            is_in_use = reason is NotNow.SPOOL_IN_USE and filament.spool_id is not None

            return CannotStartView(
                **dict(row),
                reason=reason or NotNow.TOO_LONG,
                spool=stock,
                in_use_by=self._in_use_by.get(filament.spool_id)
                if is_in_use and filament.spool_id is not None
                else None,
                short_g=filament.short_g if reason is NotNow.TOO_LITTLE_FILAMENT else None,
                # Only when it is the time that stands in the way.
                ends_at=ends_at if reason is NotNow.TOO_LONG else None,
            )

        effect, delay = self._effect_of(candidate, duration_s)
        is_named = effect is StartEffect.DELAYS_PLAN and delay is not None

        return CanStartView(
            **dict(row),
            times=TimesView(
                starts_at=starts_at,
                ends_at=ends_at,
                off_bed_at=self._question.off_bed_after(ends_at),
                start_is_tentative=False,
                end_is_tentative=False,
            ),
            effect=effect,
            delays_plan_s=delay.seconds if is_named and delay is not None else None,
            plan_ends_before_at=delay.before if is_named and delay is not None else None,
            plan_ends_now_at=delay.now if is_named and delay is not None else None,
            left_after_g=filament.left_g,
        )

    def _row(self, candidate: _Candidate, filament: _Filament) -> StartNowRow:
        plate = candidate.plate
        run = candidate.run

        return StartNowRow(
            run_id=None if run is None else run.run_id,
            plate_id=plate.plate_id,
            model_id=plate.model_id,
            name=plate.name,
            number=plate.slicer_plate_id,
            project_name=candidate.model_name,
            is_demo=candidate.is_demo,
            duration_s=candidate.figures.duration_s,
            spools=[
                spool
                for spool_id in filament.spools
                if (spool := self._spool(spool_id)) is not None
            ],
            shape_not_checked=plate.shape_not_checked,
            waste_missing=candidate.figures.waste_missing,
        )

    def _spool(self, spool_id: UUID) -> SpoolInPlan | None:
        stock = self._question.spools.get(spool_id)

        if stock is None:
            return None

        return SpoolInPlan(
            spool_id=stock.spool_id,
            label=stock.label,
            code=stock.code,
            colour_hex=stock.colour_hex,
        )

    def _why_not(self, candidate: _Candidate, filament: _Filament) -> NotNow | None:
        """The first that applies, in the order of ``NotNow``."""
        found: set[NotNow] = set()
        figures = candidate.figures

        if filament.reason is not None:
            found.add(filament.reason)

        if figures.estimate_id is None or figures.duration_s is None:
            state = figures.state
            found.add(
                NotNow.NO_ESTIMATE
                if state is None
                else _REASON_OF_STATE.get(state, NotNow.NO_ESTIMATE)
            )

        run = candidate.run

        if run is not None:
            # The repeat after a fit check can't be printed before its new slice is there.
            if run.waits_for_slice:
                found.add(NotNow.OLD_ESTIMATE)

            if self._question.book.fit_check_before(run.run_id) is not None:
                found.add(NotNow.WAITS_FOR_FIT)

        return next((reason for reason in NotNow if reason in found), None)

    # --- Filament ------------------------------------------------------------------------------

    def _filament_for(self, candidate: _Candidate) -> _Filament:
        """Only what is free on loaded spools. A plate of the plan uses its own reservation."""
        found: list[UUID] = []
        left: list[Decimal] = []
        # Two colours of one plate can come from one spool. Without what is reserved for them.
        taken: dict[UUID, Decimal] = {}

        for channel in candidate.figures.channels:
            needed = reserve_grams(channel.grams, self._policy)
            own = self._reserved_spool(candidate.run, channel, needed, taken)

            if own is not None:
                found.append(own)
                continue

            one = self._from_free(candidate, channel, needed, taken)

            if one.reason is not None:
                return one

            found += one.spools
            left += [] if one.left_g is None else [one.left_g]

        return _Filament(spools=tuple(found), left_g=min(left, default=None))

    def _reserved_spool(
        self,
        run: RunInBook | None,
        channel: ChannelFigures,
        needed: Decimal | None,
        taken: dict[UUID, Decimal],
    ) -> UUID | None:
        """The loaded spool where enough is reserved for this colour, and is still there."""
        if needed is None:
            return None

        for spool_id in sorted(self._loaded):
            if self._reserved_on(spool_id, run, channel) < needed:
                continue

            if self._room_on(spool_id, run, channel) - taken.get(spool_id, _ZERO) >= needed:
                return spool_id

        return None

    def _reserved_on(
        self, spool_id: UUID, run: RunInBook | None, channel: ChannelFigures
    ) -> Decimal:
        """By the reservations of now. The plan still names filament that is released since."""
        stock = self._question.stock.get(spool_id)

        if run is None or stock is None:
            return _ZERO

        return held_by(stock, {(run.run_id, channel.channel)})

    def _from_free(
        self,
        candidate: _Candidate,
        channel: ChannelFigures,
        needed: Decimal | None,
        taken: dict[UUID, Decimal],
    ) -> _Filament:
        fitting = [
            stock
            for spool_id in self._loaded
            if (stock := self._question.spools.get(spool_id)) is not None
            and stock.simulated == candidate.is_demo
            and _is_made_for(stock, channel)
        ]

        if not fitting:
            return _Filament(reason=NotNow.SPOOL_NOT_LOADED)

        amounts = {
            stock.spool_id: self._room_on(stock.spool_id, candidate.run, channel)
            - taken.get(stock.spool_id, _ZERO)
            for stock in fitting
        }
        best = max(sorted(amounts), key=lambda spool_id: amounts[spool_id])

        if needed is not None and amounts[best] >= needed:
            reserved_g = self._reserved_on(best, candidate.run, channel)
            taken[best] = taken.get(best, _ZERO) + max(needed - reserved_g, _ZERO)
            net_g = self._free[best].net_g
            left_g = None if net_g is None else net_g - (channel.grams or _ZERO)

            return _Filament(spools=(best,), left_g=None if left_g is None else max(left_g, _ZERO))

        in_use = [spool_id for spool_id in sorted(amounts) if _is_held_whole(self._free[spool_id])]

        if in_use:
            return _Filament(reason=NotNow.SPOOL_IN_USE, spool_id=in_use[0])

        return _Filament(
            reason=None if needed is None else NotNow.TOO_LITTLE_FILAMENT,
            spool_id=best,
            short_g=None if needed is None else needed - amounts[best],
        )

    def _room_on(self, spool_id: UUID, run: RunInBook | None, channel: ChannelFigures) -> Decimal:
        """What this colour can have of it, with its own reservation. Without what new figures of
        planned plates ask more than the plan holds (C59)."""
        wanted_g = sum(
            (
                extra_g
                for (run_id, _, on), extra_g in self._extra.items()
                if on == spool_id and (run is None or run_id != run.run_id)
            ),
            _ZERO,
        )

        if run is None:
            return max((self._free[spool_id].new_plates_g or _ZERO) - wanted_g, _ZERO)

        stock = self._question.stock.get(spool_id)

        if stock is None:
            return _ZERO

        lines = {(run.run_id, channel.channel)}

        return room_for(stock, lines, wanted_by_others_g=wanted_g) or _ZERO

    # --- What it does to the plan --------------------------------------------------------------

    def _effect_of(
        self, candidate: _Candidate, duration_s: int
    ) -> tuple[StartEffect, _Delay | None]:
        accepted = self._question.accepted

        if accepted is None:
            return StartEffect.NO_PLAN, None

        coming = [
            run
            for run in accepted.runs
            if run.place is not None
            and run.run_id in self._question.book.runs
            and self._question.book.runs[run.run_id].is_open
        ]
        planned = candidate.planned

        if planned is not None and coming and coming[0].run_id == planned.run_id:
            return StartEffect.NEXT_IN_PLAN, None

        if planned is not None and planned.place is not None:
            delay = self._delay_when_first(coming, planned)
        else:
            if duration_s not in self._delays:
                self._delays[duration_s] = self._delay_by(duration_s)

            delay = self._delays[duration_s]

        if delay is None:
            return StartEffect.NO_EFFECT if not coming else StartEffect.DELAYS_PLAN, None

        return (StartEffect.DELAYS_PLAN if delay.seconds > 0 else StartEffect.NO_EFFECT), delay

    def _delay_by(self, duration_s: int) -> _Delay | None:
        """With a print before the next plate, and the order of the plan kept."""
        before = forecast(self._session)
        now = forecast(self._session, first=[ExtraPrint(duration_s)])

        if before is None or now is None:
            return None

        return _delay(before.last_print_ends_at, now.last_print_ends_at)

    def _delay_when_first(self, coming: Sequence[PlanRun], moved: PlanRun) -> _Delay | None:
        """A plate of the plan that takes the first place: the others keep their order."""
        rest = [run for run in coming if run.run_id != moved.run_id]

        return _delay(self._end_of(coming), self._end_of([moved, *rest]))

    def _end_of(self, runs: Sequence[PlanRun]) -> datetime | None:
        free_at = self._question.bed.free_from(self._now)

        for run in runs:
            if free_at is None or run.duration_s is None:
                return None

            start = self._calendar.first_start(
                self._calendar.attended,
                ready=to_seconds(free_at),
                lead=self._question.settings.swap_time_s,
                duration=run.duration_s,
                awake=self._is_awake(run),
            )
            free_at = None if start is None else to_instant(start + run.duration_s)

        return free_at

    def _is_awake(self, run: PlanRun) -> bool:
        overnight = self._question.book.runs[run.run_id].overnight

        if overnight == "as_rules":
            return not self._question.settings.prints_may_run_overnight

        return overnight == "never"


@dataclass(frozen=True)
class _Delay:
    seconds: int
    before: datetime
    now: datetime


def _delay(before: datetime | None, now: datetime | None) -> _Delay | None:
    if before is None or now is None:
        return None

    return _Delay(max(int((now - before).total_seconds()), 0), before, now)


def _local(moment: datetime) -> datetime:
    return moment.astimezone(local_timezone())


def _place_of(planned: PlanRun | None) -> tuple[bool, int]:
    place = None if planned is None else planned.place

    return (place is None, place or 0)


def _is_made_for(stock: SpoolStock, channel: ChannelFigures) -> bool:
    colour = imports.colour_name(stock.colour_name, stock.colour_hex)

    return (
        channel.material is not None
        and channel.colour_name is not None
        and colour is not None
        and stock.material is not None
        and stock.material.casefold() == channel.material.casefold()
        and colour.casefold() == channel.colour_name.casefold()
    )


def _is_held_whole(free: FreeFilament) -> bool:
    return any(hold.held_as is HeldAs.WHOLE_SPOOL and hold.counts for hold in free.holds)
