"""The rows, days and visits of a stored plan, for a proposal and an earlier version."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from filamentry.core.clock import local_timezone
from filamentry.planner.engine.calendar import Calendar, Span, to_instant, to_seconds
from filamentry.planner.engine.reserve import reserve_grams
from filamentry.planner.explain.names import PlanNames
from filamentry.planner.explain.sentences import title_of
from filamentry.planner.plan_contracts import (
    DraftKind,
    LeftOut,
    LeftOutBy,
    NewPlan,
    PlanLeftOutReason,
    PlanLine,
    PlanRun,
    PlanState,
    RowStatus,
    StoredPlan,
    draft_field,
)
from filamentry.planner.problem.bed import look_at_bed
from filamentry.planner.problem.book import Book, BookReader, FitCheck
from filamentry.planner.problem.build import planner_now, reserve_policy
from filamentry.planner.problem.hours import dates_from, hours_for_engine
from filamentry.planner.problem.wishes import Wishes
from filamentry.planner.schemas_plan import (
    DayView,
    LeftOutView,
    MoveView,
    PlannedLineView,
    PlanRowView,
    PlanSummaryView,
    PlateView,
    SpanView,
    TimesView,
    TotalsView,
    VisitStepView,
    VisitView,
)
from filamentry.printer import service as printer
from filamentry.printer.contracts import AttemptState, AttemptSummary
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotContent, SlotKind

_STATUS_OF_REASON = {
    PlanLeftOutReason.NO_ESTIMATE: RowStatus.NO_ESTIMATE,
    PlanLeftOutReason.NEEDS_NEW_SLICE: RowStatus.NEEDS_NEW_SLICE,
    PlanLeftOutReason.OLD_ESTIMATE: RowStatus.OLD_ESTIMATE,
    PlanLeftOutReason.NOT_CONFIRMED: RowStatus.NOT_CONFIRMED,
    PlanLeftOutReason.SPOOL_NOT_WEIGHED: RowStatus.SPOOL_NOT_WEIGHED,
    PlanLeftOutReason.SPOOL_IN_USE: RowStatus.SPOOL_IN_USE,
    PlanLeftOutReason.NO_SPOOL: RowStatus.NO_SPOOL,
    PlanLeftOutReason.DEADLINE: RowStatus.DEADLINE,
    PlanLeftOutReason.TOO_LITTLE_FILAMENT: RowStatus.TOO_LITTLE_FILAMENT,
    PlanLeftOutReason.WAITS_FOR_PLATE: RowStatus.WAITS_FOR_PLATE,
    # K61 has no words of its own for it: the time was up, so no spool or time was found.
    PlanLeftOutReason.NOT_FOUND: RowStatus.TOO_LITTLE_FILAMENT,
}


def summary_of(session: Session, plan: StoredPlan) -> PlanSummaryView:
    """With the title that follows from its first cause."""
    return PlanSummaryView(
        plan_id=plan.plan_id,
        number=plan.number,
        title=title_of(plan.causes),
        state=plan.state,
        made_at=plan.made_at,
        accepted_at=plan.accepted_at,
        closed_at=plan.closed_at,
        totals=TotalsView.model_validate(plan.totals),
        is_demo=plan.is_demo,
    )


def rows_of(session: Session, plan: StoredPlan) -> list[PlanRowView]:
    """In the order of the plan, and what is left out after it."""
    return PlanReader(session, plan).rows()


def days_of(session: Session, plan: StoredPlan) -> list[DayView]:
    return PlanReader(session, plan).days()


def visits_of(session: Session, plan: StoredPlan) -> list[VisitView]:
    return PlanReader(session, plan).visits()


def moves_between(session: Session, before: StoredPlan, now: StoredPlan) -> list[MoveView]:
    """Only plates whose start, place or spool differs."""
    return moves_of(PlanNames(session, before, now), before, now)


def not_stored(plan: NewPlan, accepted: StoredPlan | None, at: datetime) -> StoredPlan:
    """A plan that is only looked at, in the form that the views read."""
    values = {name: getattr(plan, name) for name in NewPlan.__dataclass_fields__}

    return StoredPlan(
        **values,
        plan_id=uuid4(),
        state=PlanState.PROPOSAL,
        number=None,
        previous_plan_id=None if accepted is None else accepted.plan_id,
        made_at=at,
        accepted_at=None,
        closed_at=None,
    )


def moves_of(names: PlanNames, before: StoredPlan, now: StoredPlan) -> list[MoveView]:
    old = {run.run_id: run for run in before.runs}
    moves: list[MoveView] = []

    for run in now.runs:
        # What was printed can't move.
        if run.had_started:
            continue

        earlier = old.get(run.run_id)
        # A plate that was left out had no place, and one that is new wasn't there.
        same_out = (earlier is None or earlier.place is None) and run.place is None
        is_same = earlier is not None and _what_shows(earlier) == _what_shows(run)

        if same_out or is_same:
            continue

        moves.append(
            MoveView(
                plate=names.plate(run),
                place_before=None if earlier is None else earlier.place,
                place_now=run.place,
                starts_before_at=None if earlier is None else earlier.starts_at,
                starts_now_at=run.starts_at,
                spools_before=[] if earlier is None else names.spools(earlier),
                spools_now=names.spools(run),
            )
        )

    return moves


def _what_shows(run: PlanRun) -> tuple[object, ...]:
    return (run.place, run.starts_at, tuple(line.spool_id for line in run.lines))


@dataclass(frozen=True)
class _Around:
    """What is known now about the plates, beside the plan itself."""

    book: Book
    attempts: dict[UUID, AttemptSummary]
    ended: frozenset[UUID]
    in_use_by: dict[UUID, str]
    loaded: dict[int, UUID | None] = field(default_factory=dict)
    unknown_slots: frozenset[int] = frozenset()
    progress: dict[UUID, float | None] = field(default_factory=dict)


class PlanReader:
    """Everything a page shows of one plan. Reads the facts once."""

    def __init__(
        self, session: Session, plan: StoredPlan, *, names: PlanNames | None = None
    ) -> None:
        self._session = session
        self.plan = plan
        self.names = names or PlanNames(session, plan)
        self._around = _look_around(session, plan)
        self._policy = reserve_policy(plan.made_with.settings)

    # --- Rows ----------------------------------------------------------------------------------

    def rows(self) -> list[PlanRowView]:
        tentative = self._tentative_from()

        return [self._row(run, tentative) for run in self.plan.runs]

    def _tentative_from(self) -> int | None:
        """The place of the first plate whose end isn't sure: a repeat without its new slice."""
        places = [run.place for run in self.plan.runs if run.is_placeholder and run.place]

        return min(places, default=None)

    def _row(self, run: PlanRun, tentative_from: int | None) -> PlanRowView:
        in_book = self._around.book.runs.get(run.run_id)
        attempt = self._around.attempts.get(run.run_id)
        waits_for = None if run.had_started else self._waits_for(run)
        plate = self.names.plates.get(run.plate_id)
        # Without the numbers of an unknown count.
        has_good = attempt is not None and attempt.contents_known and attempt.usage_confirmed

        return PlanRowView(
            plate=self.names.plate(run),
            place=run.place,
            status=self._status(run, attempt, waits_for),
            progress_pct=None if attempt is None else self._around.progress.get(attempt.attempt_id),
            good_pieces=(
                sum(one.good or 0 for one in attempt.contents)
                if attempt is not None and has_good
                else None
            ),
            pieces=(
                sum(one.copies for one in plate.contents)
                if plate is not None and plate.contents_known
                else None
            ),
            lines=[self.line(run, line) for line in run.lines],
            duration_s=run.duration_s,
            times=self.times(run, tentative_from),
            left_out=None if run.left_out is None else self.left_out(run, run.left_out),
            waste_missing=any(line.waste_missing for line in run.lines),
            shape_not_checked=plate is not None and plate.shape_not_checked,
            is_placeholder=run.is_placeholder,
            is_pinned=self._is_pinned(run),
            is_optional=in_book is not None and in_book.is_optional,
            overnight=self._overnight(run, "as_rules" if in_book is None else in_book.overnight),
            waits_for_fit_of=self.names.plate_of(waits_for),
            attempt_id=None if attempt is None else attempt.attempt_id,
            is_in_accepted_plan=self.plan.state is PlanState.ACCEPTED and run.place is not None,
            has_started=run.had_started or attempt is not None,
        )

    def _is_pinned(self, run: PlanRun) -> bool:
        pin = self.plan.draft.get(draft_field(DraftKind.PIN, run.run_id))

        return pin is not None and pin["place"] is not None

    def _overnight(self, run: PlanRun, chosen: str) -> str:
        switches = self.plan.night_switches

        if switches is not None and run.plate_id in switches.exception_plate_ids:
            return "always"

        return chosen

    def _waits_for(self, run: PlanRun) -> UUID | None:
        return self._around.book.fit_check_before(run.run_id)

    def _status(
        self, run: PlanRun, attempt: AttemptSummary | None, waits_for: UUID | None
    ) -> RowStatus:
        if attempt is not None:
            return self._status_of_print(attempt)

        if run.left_out is not None:
            if run.left_out.by is LeftOutBy.OWNER or run.left_out.reason is None:
                return RowStatus.LEFT_OUT_BY_YOU

            return _STATUS_OF_REASON[run.left_out.reason]

        if run.is_placeholder:
            return RowStatus.WAITS_FOR_SLICE

        return RowStatus.PLANNED if waits_for is None else RowStatus.WAITS_FOR_FIT

    def _status_of_print(self, attempt: AttemptSummary) -> RowStatus:
        is_running = attempt.state is AttemptState.RUNNING

        if is_running and attempt.attempt_id not in self._around.ended:
            return RowStatus.PRINTING

        if is_running or not attempt.usage_confirmed:
            return RowStatus.TO_CONFIRM

        if attempt.state is AttemptState.FAILED:
            return RowStatus.FAILED

        if attempt.state is AttemptState.CANCELLED:
            return RowStatus.CANCELLED

        if attempt.state is AttemptState.ENDED_UNKNOWN:
            return RowStatus.TO_CONFIRM

        is_short = any(one.good is not None and one.good < one.copies for one in attempt.contents)

        return RowStatus.PARTLY_GOOD if is_short else RowStatus.FINISHED

    def times(self, run: PlanRun, tentative_from: int | None = None) -> TimesView:
        is_after = tentative_from is not None and (run.place or 0) > tentative_from

        return TimesView(
            starts_at=run.starts_at,
            ends_at=run.ends_at,
            off_bed_at=run.off_bed_at,
            start_is_tentative=is_after,
            end_is_tentative=is_after or run.is_placeholder,
        )

    def line(self, run: PlanRun, line: PlanLine) -> PlannedLineView:
        plate = self.names.plates.get(run.plate_id)
        channels = () if plate is None else plate.channels
        own = next((one for one in channels if one.channel == line.channel), None)
        spool = None if line.spool_id is None else self.names.stock.get(line.spool_id)
        slot = line.slot
        # What is planned on another filament has the colour of its spool.
        material = spool.material if spool is not None else None if own is None else own.material
        named = spool or own
        is_unknown = slot is not None and slot in self._around.unknown_slots

        return PlannedLineView(
            channel=line.channel,
            material=material,
            colour_name=None if named is None else named.colour_name,
            colour_hex=None if named is None else named.colour_hex,
            spool=self.names.spool(line.spool_id),
            slot=slot,
            takes_out=self.names.spool(line.takes_out_spool_id),
            slot_is_loaded=slot is not None and self._is_loaded_by(run, slot, line.spool_id),
            slot_is_unknown=is_unknown and self._is_first_in(run, slot),
            estimate_g=line.estimate_g,
            reserved_g=line.reserved_g,
            needed_g=reserve_grams(line.estimate_g, self._policy),
            estimate_state=run.estimate_state,
            grams_unknown=False,
        )

    def _is_loaded_by(self, run: PlanRun, slot: int, spool_id: UUID | None) -> bool:
        """Whether it is there already when this plate starts: now, or for a plate before it."""
        inside = self._around.loaded.get(slot)

        for one in self._before(run):
            for line in one.lines:
                if line.slot == slot:
                    inside = line.spool_id

        return spool_id is not None and inside == spool_id

    def _is_first_in(self, run: PlanRun, slot: int | None) -> bool:
        return not any(line.slot == slot for one in self._before(run) for line in one.lines)

    def _before(self, run: PlanRun) -> list[PlanRun]:
        return [
            one
            for one in self.plan.runs
            if one.place is not None
            and run.place is not None
            and one.place < run.place
            and not one.had_started
        ]

    def left_out(self, run: PlanRun, left_out: LeftOut) -> LeftOutView:
        plate = self.names.plates.get(run.plate_id)
        channel = next(
            (
                one
                for one in (() if plate is None else plate.channels)
                if one.channel == left_out.channel
            ),
            None,
        )
        in_use_by = None if left_out.spool_id is None else self._in_use_by(left_out)

        return LeftOutView(
            by=left_out.by,
            reason=left_out.reason,
            channel=left_out.channel,
            material=None if channel is None else channel.material,
            colour_name=None if channel is None else channel.colour_name,
            spool=self.names.spool(left_out.spool_id),
            needed_g=left_out.needed_g,
            short_g=left_out.short_g,
            at_least=left_out.at_least,
            waits_for=self.names.plate_of(left_out.waits_for_run_id),
            in_use_by=in_use_by,
        )

    def _in_use_by(self, left_out: LeftOut) -> str | None:
        if left_out.spool_id is None:
            return None

        is_about_it = left_out.reason is PlanLeftOutReason.SPOOL_IN_USE or left_out.at_least

        return self._around.in_use_by.get(left_out.spool_id) if is_about_it else None

    # --- Days and visits -----------------------------------------------------------------------

    def _calendar(self) -> tuple[Calendar, date, int] | None:
        moments = [
            moment
            for run in self.plan.runs
            for moment in (run.starts_at, run.off_bed_at or run.ends_at)
            if moment is not None and run.place is not None
        ]

        if not moments:
            return None

        zone = local_timezone()
        first_day = min(moments).astimezone(zone).date()
        last_day = max(moments).astimezone(zone).date()
        settings = self.plan.made_with.settings
        hours = hours_for_engine(settings, dates_from(self._session, first_day))
        day_count = (last_day - first_day).days + 1

        # A day more, for the swap that takes off the last one.
        return Calendar(hours, first_day, day_count + 1), first_day, day_count

    def days(self) -> list[DayView]:
        found = self._calendar()

        if found is None:
            return []

        calendar, first_day, day_count = found

        return [
            _day_view(calendar, first_day + timedelta(days=offset)) for offset in range(day_count)
        ]

    def visits(self) -> list[VisitView]:
        """One stretch of swap hours in which at least one thing is done."""
        found = self._calendar()
        planned = [run for run in self.plan.runs if run.place is not None and not run.had_started]

        if found is None or not planned:
            return []

        calendar, *_ = found
        swap = timedelta(seconds=self.plan.made_with.settings.swap_time_s)
        tentative_from = self._tentative_from()
        by_window: dict[int, list[VisitStepView]] = {}
        started = [run for run in self.plan.runs if run.had_started]
        on_bed: PlanRun | None = started[-1] if started else None

        if on_bed is not None and on_bed.ends_at is not None and self._is_taken_off(on_bed):
            on_bed = None

        last_with_times: PlanRun | None = None

        for run in planned:
            if run.starts_at is None:
                continue

            swap_from = run.starts_at - swap
            step = VisitStepView(
                at=swap_from,
                is_tentative=self.times(run, tentative_from).start_is_tentative,
                takes_off=None if on_bed is None else self.names.plate(on_bed),
                starts=self.names.plate(run),
                lines=[self.line(run, line) for line in run.lines],
                checks_fit_of=self._fit_to_check(run),
            )
            _add_step(by_window, calendar, step, run.starts_at)
            on_bed = last_with_times = run

        if last_with_times is not None and last_with_times.off_bed_at is not None:
            step = VisitStepView(
                at=last_with_times.off_bed_at,
                is_tentative=self.times(last_with_times, tentative_from).end_is_tentative,
                takes_off=self.names.plate(last_with_times),
                starts=None,
                lines=[],
                checks_fit_of=None,
            )
            _add_step(by_window, calendar, step, last_with_times.off_bed_at + swap)

        return [
            VisitView(
                window_start_at=to_instant(calendar.windows[window].begin),
                window_end_at=to_instant(calendar.windows[window].end),
                is_tentative=any(step.is_tentative for step in steps),
                steps=steps,
            )
            for window, steps in sorted(by_window.items())
        ]

    def _is_taken_off(self, run: PlanRun) -> bool:
        """The app can't see the bed: a print that is confirmed counts as taken off."""
        attempt = self._around.attempts.get(run.run_id)

        return attempt is not None and attempt.usage_confirmed

    def _fit_to_check(self, run: PlanRun) -> PlateView | None:
        """Only at the first plate that waits for that check."""
        check = self._check_of(run)

        if check is None:
            return None

        first = min(
            (
                one
                for one in self.plan.runs
                if one.run_id in check.waiting_run_ids and one.place is not None
            ),
            key=lambda one: one.place or 0,
            default=None,
        )

        if first is None or first.run_id != run.run_id:
            return None

        return self.names.plate_of(check.test_run_id)

    def _check_of(self, run: PlanRun) -> FitCheck | None:
        return next(
            (
                check
                for check in self._around.book.fit_checks
                if run.run_id in check.waiting_run_ids
            ),
            None,
        )


def _add_step(
    by_window: dict[int, list[VisitStepView]],
    calendar: Calendar,
    step: VisitStepView,
    ends_at: datetime,
) -> None:
    # Of the end: a swap lies completely in one line of hours. Hours that changed since the plan
    # was made can leave it outside.
    window = calendar.window_at(to_seconds(ends_at))

    if window is not None:
        by_window.setdefault(window, []).append(step)


def _day_view(calendar: Calendar, day: date) -> DayView:
    zone = local_timezone()
    begin = to_seconds(datetime.combine(day, datetime.min.time(), zone))
    end = to_seconds(datetime.combine(day + timedelta(days=1), datetime.min.time(), zone))

    def within(spans: Sequence[Span]) -> list[SpanView]:
        return [
            SpanView(
                from_at=to_instant(max(span.begin, begin)),
                until_at=to_instant(min(span.end, end)),
            )
            for span in spans
            if span.begin < end and span.end > begin
        ]

    return DayView(
        day=day,
        starts_at=to_instant(begin),
        ends_at=to_instant(end),
        swap_hours=within(calendar.windows),
        asleep=within(calendar.sleeps),
    )


# --- Facts of now ---------------------------------------------------------------------------------


def _look_around(session: Session, plan: StoredPlan) -> _Around:
    now = planner_now(session)
    source = printer.source_state(session)
    run_ids = [run.run_id for run in plan.runs]
    book = BookReader(session, Wishes.stored(plan.draft)).read()
    attempts = {
        one.planned_run_id: one
        for one in printer.attempts_for_runs(session, run_ids)
        if one.planned_run_id is not None
    }
    places = [
        place
        for place in spools.slot_states(session, source.printer_id, source.channels).slots
        if place.slot_kind is SlotKind.FEEDER and place.channel is not None
    ]

    return _Around(
        book=book,
        attempts=attempts,
        ended=look_at_bed(session, now, source).ended,
        in_use_by=prints_on_spools(session),
        loaded={place.channel: place.spool_id for place in places if place.channel is not None},
        unknown_slots=frozenset(
            place.channel
            for place in places
            if place.channel is not None and place.content is SlotContent.UNKNOWN
        ),
        progress={
            one.attempt_id: one.progress_pct.value for one in printer.active_attempts(session)
        },
    )


def prints_on_spools(session: Session) -> dict[UUID, str]:
    """The name of the oldest print that isn't settled, per spool that it uses or may use."""
    found: dict[UUID, str] = {}

    for one in printer.unsettled_prints(session):
        for filament in one.filaments:
            for spool in filament.spools:
                if filament.estimate_g is None and one.name is not None:
                    found.setdefault(spool.spool_id, one.name)

    return found
