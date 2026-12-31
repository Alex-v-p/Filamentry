"""When the plates of the accepted plan print, as it looks now.

Order and spools are fixed. The times follow from the end of the running print, with the engine's
calendar and swap rule and without the solver. Nothing is stored.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from functools import cached_property
from itertools import pairwise
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.clock import local_timezone
from filamentry.planner import stored_dates
from filamentry.planner.contracts import PlannerDate
from filamentry.planner.engine.calendar import Calendar, to_instant, to_seconds
from filamentry.planner.first_moment import operator_hours
from filamentry.planner.follow import print_log
from filamentry.planner.follow.facts import (
    OpenPrint,
    PlanNow,
    StartedRun,
    in_order,
    read_plan_now,
)
from filamentry.planner.follow.schedule import (
    Bed,
    NextPrint,
    Schedule,
    TimedPrint,
    Visit,
    first_start,
    latest_arrival,
    make_schedule,
)
from filamentry.planner.models import DateRow
from filamentry.planner.plan_contracts import (
    ExtraPrint,
    Forecast,
    ForecastRun,
    ForecastVisit,
    PlanRun,
)
from filamentry.printer import service as printer
from filamentry.printer.contracts import SourceKind

_DAY_S = 24 * 60 * 60
# Beyond the prints themselves: days away, and the hours between two visits.
_SPARE_DAYS = 60


def forecast(session: Session, *, first: Sequence[ExtraPrint] = ()) -> Forecast | None:
    """None: there is no accepted plan. ``first``: prints that would go before the next plate, to
    see how much they delay the plan."""
    now = read_plan_now(session)

    return None if now is None else forecast_of(now, first=first)


def forecast_of(now: PlanNow, *, first: Sequence[ExtraPrint] = ()) -> Forecast:
    """For who has read the plan already."""
    if not now.is_followed or now.needs_new_plan:
        planned = _as_planned(now)

        # Nobody can tell what they do to a plan on another clock.
        if first and now.needs_new_plan:
            return replace(planned, last_print_ends_at=None, off_bed_at=None)

        return planned

    if any(one.ends_at is None for one in now.running):
        return _without_times(now)

    return _Following(now, first).forecast()


def next_print(now: PlanNow, run_id: UUID) -> NextPrint | None:
    """A plate that is still to be printed, with the rules that decide when it can start."""
    return next((one for one in _Following(now, ()).queue if one.key == run_id), None)


def end_when_started_at(now: PlanNow, start_at: datetime) -> datetime | None:
    """The end of the last print, had the next plate started then. For "instead of ..." of a visit
    that was missed."""
    following = _Following(now, ())
    swap_s = now.plan.made_with.settings.swap_time_s
    schedule = make_schedule(
        following.calendar,
        Bed(free_from=to_seconds(start_at) - swap_s),
        following.queue,
        swap_s,
    )

    return None if schedule.end is None else to_instant(schedule.end)


# --- The times from now on ------------------------------------------------------------------------


@dataclass(frozen=True)
class _Extra:
    """The key of a print that isn't in the plan."""

    number: int


class _Following:
    def __init__(self, now: PlanNow, first: Sequence[ExtraPrint]) -> None:
        self._now = now
        self._first = first
        self._settings = now.plan.made_with.settings
        self.calendar = calendar_of(now)
        self._bed = _bed_of(now)

    def forecast(self) -> Forecast:
        now = self._now
        schedule = make_schedule(self.calendar, self._bed, self.queue, self._settings.swap_time_s)
        latest = latest_arrival(self.calendar, self._bed, self.queue, self._settings.swap_time_s)
        timed = {one.key: one for one in schedule.prints}
        runs = self._runs(timed)
        waiting = [one for one in runs if not one.has_started]
        has_every_end = all(one.ends_at is not None for one in waiting)

        return Forecast(
            plan_id=now.plan.plan_id,
            made_at=now.now,
            has_clock_times=True,
            end_known_from=now.running[-1].end_known_from if now.running else None,
            runs=runs,
            visits=tuple(self.visit(one) for one in schedule.visits),
            last_print_ends_at=self._last_end(schedule, runs) if has_every_end else None,
            off_bed_at=self._off_bed(schedule, runs) if has_every_end else None,
            latest_arrival_at=None if latest is None else to_instant(latest),
        )

    # --- What is still to be printed ---

    @cached_property
    def queue(self) -> list[NextPrint]:
        extra = [
            NextPrint(_Extra(number), one.duration_s) for number, one in enumerate(self._first)
        ]

        return [*extra, *(self._next_print(run) for run in self._order)]

    @cached_property
    def _order(self) -> list[PlanRun]:
        """In the order of the plan, except that the repeat of a test can't be the next one while
        its new slice isn't there: a plate that doesn't wait for it goes first."""
        order = list(self._now.to_print)

        if not order or not self._now.waits_for_slice(order[0]):
            return order

        waiting = self._now.waiting_for(order[0])

        for place, run in enumerate(order[1:], start=1):
            if run.run_id not in waiting and not self._now.waits_for_slice(run):
                return [run, *order[:place], *order[place + 1 :]]

        return order

    def _next_print(self, run: PlanRun) -> NextPrint:
        is_unknown = run.run_id in self._without_times

        return NextPrint(
            run.run_id,
            None if is_unknown else run.duration_s,
            not_before=self._waits_until(run),
            is_awake=self._is_awake(run),
        )

    @cached_property
    def _without_times(self) -> set[UUID]:
        """Nobody knows how long it takes, or when the new slice comes; nor when what waits for it
        can start."""
        found: set[UUID] = set()

        for run in self._now.to_print:
            is_unknown = run.duration_s is None or (
                run.starts_at is None and self._now.waits_for_slice(run)
            )

            if is_unknown:
                found |= {run.run_id, *self._now.waiting_for(run)}

        return found

    def _is_awake(self, run: PlanRun) -> bool:
        row = self._now.plate_row(run)
        overnight = "as_rules" if row is None else row.overnight

        if overnight == "as_rules":
            return not self._settings.prints_may_run_overnight

        return overnight == "never"

    def _waits_until(self, run: PlanRun) -> int:
        """The start of the plan, when the plan waited there on purpose: for a new slice, so that
        a print doesn't end at night, or to save a visit. Else 0: it starts as soon as it can."""
        if run.starts_at is None or run.duration_s is None:
            return 0

        planned = to_seconds(run.starts_at)

        if self._now.waits_for_slice(run):
            return planned

        ready = self._ready_in_plan(run)

        if ready is None:
            return 0

        waited_for_another = self._waited_for_another_print(run)

        if waited_for_another:
            ready = max([ready, *self._ends_of_others])

        soonest = first_start(
            self.calendar,
            NextPrint(run.run_id, run.duration_s, is_awake=self._is_awake(run)),
            ready,
            self._settings.swap_time_s,
        )

        if soonest is None or planned <= soonest:
            return 0

        # The plan waited for that other print, and doesn't say until when. Only a night that is
        # still in the way after its end shows that it waited for something else too.
        if waited_for_another and not (
            self._settings.avoid_night_ends
            and self.calendar.sleep_at(soonest + run.duration_s) is not None
        ):
            return 0

        return planned

    def _ready_in_plan(self, run: PlanRun) -> int | None:
        """From when the bed was free for it in the plan, which never was before the plan was made.
        None: the plan had no end for the print before it."""
        made_at = to_seconds(self._now.plan.made_at)
        before = self._planned_before.get(run.run_id)

        if before is None:
            return made_at

        return None if before.ends_at is None else max(made_at, to_seconds(before.ends_at))

    def _waited_for_another_print(self, run: PlanRun) -> bool:
        """It was the next one, while something that isn't in the plan was printing."""
        before = self._planned_before.get(run.run_id)

        if before is not None and not before.had_started:
            return False

        return bool(self._others_then)

    @cached_property
    def _others_then(self) -> list[print_log.PrintThen]:
        """What printed when the plan was made, and isn't in it."""
        planned = {one.run_id for one in self._now.plan.runs}
        running = print_log.running_at(
            self._now.session,
            self._now.plan.made_at,
            with_demo=self._now.source.kind is SourceKind.DEMO,
        )

        return [one for one in running if one.planned_run_id not in planned]

    @cached_property
    def _ends_of_others(self) -> list[int]:
        """As far as they are known: the real end, else the one that is expected now."""
        expected = {one.attempt_id: one.ends_at for one in self._now.open_prints}
        ends = [one.ended_by or expected.get(one.attempt_id) for one in self._others_then]

        return [to_seconds(one) for one in ends if one is not None]

    @cached_property
    def _planned_before(self) -> dict[UUID, PlanRun]:
        placed = [run for run in self._now.plan.runs if run.place is not None]

        return {run.run_id: before for before, run in pairwise(placed)}

    # --- As the forecast says it ---

    def _runs(self, timed: dict[object, TimedPrint]) -> tuple[ForecastRun, ...]:
        started = {one.run.run_id: one for one in self._now.started}
        found: list[ForecastRun] = []

        for run in _numbered([*(one.run for one in _placed(self._now)), *self._order]):
            if run.run_id in started:
                found.append(self._started(run, started[run.run_id]))
            else:
                found.append(self._coming(run, timed.get(run.run_id)))

        return self._with_tentative_times(found)

    def _started(self, run: PlanRun, one: StartedRun) -> ForecastRun:
        return ForecastRun(
            run_id=run.run_id,
            place=run.place or 0,
            swap_from=None,
            starts_at=one.starts_at,
            ends_at=one.ends_at,
            off_bed_at=self._taken_off(one.ends_at),
            has_started=True,
            has_ended=one.has_ended,
        )

    def _coming(self, run: PlanRun, times: TimedPrint | None) -> ForecastRun:
        ends_at = None if times is None else to_instant(times.end)

        return ForecastRun(
            run_id=run.run_id,
            place=run.place or 0,
            swap_from=None if times is None else to_instant(times.swap_from),
            starts_at=None if times is None else to_instant(times.start),
            ends_at=ends_at,
            off_bed_at=self._taken_off(ends_at),
            has_started=False,
            has_ended=False,
            waits_for_fit_of=self._now.fit_check_before(run),
        )

    def _taken_off(self, ends_at: datetime | None) -> datetime | None:
        if ends_at is None:
            return None

        swap = self.calendar.attended.fit(to_seconds(ends_at), self._settings.swap_time_s)

        return None if swap is None else to_instant(swap.begin)

    def _with_tentative_times(self, runs: Sequence[ForecastRun]) -> tuple[ForecastRun, ...]:
        """From the first plate on whose end isn't sure, every time says "about"."""
        planned = {run.run_id: run for run in self._now.plan.runs}
        found: list[ForecastRun] = []
        is_tentative = False

        for one in runs:
            if one.has_started:
                found.append(one)
                continue

            starts_tentative = is_tentative
            is_tentative = is_tentative or not self._now.has_the_figures_of_the_plan(
                planned[one.run_id]
            )
            found.append(
                replace(one, starts_tentative=starts_tentative, ends_tentative=is_tentative)
            )

        return tuple(found)

    def visit(self, visit: Visit) -> ForecastVisit:
        window = self.calendar.windows[visit.window]

        return ForecastVisit(
            window_start_at=to_instant(window.begin),
            window_end_at=to_instant(window.end),
            first_action_at=to_instant(visit.first_action),
            last_action_at=to_instant(visit.last_action),
            takes_off=tuple(key for key in visit.takes_off if isinstance(key, UUID)),
            starts=tuple(key for key in visit.starts if isinstance(key, UUID)),
        )

    def _last_end(self, schedule: Schedule, runs: Sequence[ForecastRun]) -> datetime | None:
        """With everything started it is the end of the last one, also when that has ended."""
        if schedule.prints:
            return None if schedule.end is None else to_instant(schedule.end)

        return max((one.ends_at for one in runs if one.ends_at is not None), default=None)

    def _off_bed(self, schedule: Schedule, runs: Sequence[ForecastRun]) -> datetime | None:
        if schedule.prints:
            return None if schedule.off_bed is None else to_instant(schedule.off_bed)

        return self._taken_off(self._last_end(schedule, runs))


def _placed(now: PlanNow) -> list[StartedRun]:
    return [one for one in now.started if one.run.place is not None]


def _numbered(runs: Sequence[PlanRun]) -> list[PlanRun]:
    return [replace(run, place=place) for place, run in enumerate(runs, start=1)]


# --- The printer ----------------------------------------------------------------------------------


def print_on_bed(now: PlanNow) -> OpenPrint | None:
    """The print that runs, or that ended and isn't confirmed. The app can't see the bed: once the
    last print it knows of is confirmed, it counts as empty."""
    if now.running:
        return now.running[-1]

    ended = [one for one in now.open_prints if not one.print.usage_confirmed]

    if not ended:
        return None

    last = max(ended, key=lambda one: _seconds(one.ends_at))
    ended_at = last.ends_at

    if ended_at is None:
        return last

    started_after = [
        *(one.starts_at for one in now.started if one.attempt.attempt_id != last.attempt_id),
        *(one.started_at for one in now.open_prints if one is not last),
    ]
    is_replaced = any(moment is not None and moment >= ended_at for moment in started_after)

    if is_replaced or printer.has_confirmed_print_since(now.session, now.source, ended_at):
        return None

    return last


def _seconds(moment: datetime | None) -> float:
    return 0 if moment is None else moment.timestamp()


def _bed_of(now: PlanNow) -> Bed:
    ends = [one.ends_at for one in now.running if one.ends_at is not None]
    on_bed = print_on_bed(now)

    return Bed(
        free_from=to_seconds(max([now.now, *ends])),
        holds=None if on_bed is None else on_bed.print.planned_run_id,
        is_empty=on_bed is None,
    )


# --- The hours ------------------------------------------------------------------------------------


def calendar_of(now: PlanNow) -> Calendar:
    """The hours that the plan was made with. New hours never move an accepted plan: the page says
    where the plan doesn't fit them."""
    plan = now.plan
    starts = [
        *(run.starts_at for run in plan.runs if run.starts_at is not None),
        *(one.starts_at for one in now.started if one.starts_at is not None),
        now.now,
    ]
    ends = [now.now, *(run.ends_at for run in plan.runs if run.ends_at is not None)]
    first_day = _local_day(min(starts))
    printing_days = sum(run.duration_s or 0 for run in plan.runs) // _DAY_S
    day_count = (_local_day(max(ends)) - first_day).days + printing_days + _SPARE_DAYS

    return Calendar(
        operator_hours(plan.made_with.settings, _dates_then(now), first_day, day_count),
        first_day,
        day_count,
    )


def _local_day(moment: datetime) -> date:
    return moment.astimezone(local_timezone()).date()


def _dates_then(now: PlanNow) -> list[PlannerDate]:
    """The dates as they were when the plan was accepted, as far as they are still there."""
    accepted_at = now.plan.accepted_at
    rows = now.session.scalars(select(DateRow).order_by(DateRow.id))

    return [
        stored_dates.date_of(row)
        for row in rows
        if accepted_at is None or row.updated_at <= accepted_at
    ]


# --- Without a forecast ---------------------------------------------------------------------------


def _without_times(now: PlanNow) -> Forecast:
    """Nobody knows when the running print ends: an order, and only the times that are real."""
    started = {one.run.run_id: one for one in now.started}
    runs = []

    for run in in_order(now):
        one = started.get(run.run_id)
        runs.append(
            ForecastRun(
                run_id=run.run_id,
                place=run.place or 0,
                swap_from=None,
                starts_at=None if one is None else one.starts_at,
                ends_at=None if one is None else one.ends_at,
                off_bed_at=None,
                has_started=one is not None,
                has_ended=one is not None and one.has_ended,
                waits_for_fit_of=None if one is not None else now.fit_check_before(run),
            )
        )

    return Forecast(
        plan_id=now.plan.plan_id,
        made_at=now.now,
        has_clock_times=False,
        end_known_from=None,
        runs=tuple(runs),
        visits=(),
        last_print_ends_at=None,
        off_bed_at=None,
        latest_arrival_at=None,
    )


def _as_planned(now: PlanNow) -> Forecast:
    """A plan from another source: the times it was accepted with, and nothing is due."""
    plan = now.plan
    swap_time = timedelta(seconds=plan.made_with.settings.swap_time_s)
    placed = [run for run in plan.runs if run.place is not None]
    runs = tuple(
        ForecastRun(
            run_id=run.run_id,
            place=run.place or 0,
            swap_from=None if run.starts_at is None else run.starts_at - swap_time,
            starts_at=run.starts_at,
            ends_at=run.ends_at,
            off_bed_at=run.off_bed_at,
            has_started=run.run_id in now.attempts,
            has_ended=run.run_id in now.attempts,
        )
        for run in placed
    )

    return Forecast(
        plan_id=plan.plan_id,
        made_at=now.now.astimezone(UTC),
        has_clock_times=all(run.starts_at is not None for run in placed),
        end_known_from=None,
        runs=runs,
        visits=_visits_as_planned(now, placed),
        last_print_ends_at=plan.totals.last_print_ends_at,
        off_bed_at=plan.totals.off_bed_at,
        latest_arrival_at=None,
    )


def _visits_as_planned(now: PlanNow, placed: Sequence[PlanRun]) -> tuple[ForecastVisit, ...]:
    """The swaps of the plan, put together per line of hours."""
    timed = [run for run in placed if run.starts_at is not None and run.duration_s is not None]

    if not timed or timed[0].starts_at is None:
        return ()

    following = _Following(now, ())
    swap_s = now.plan.made_with.settings.swap_time_s
    first = to_seconds(timed[0].starts_at) - swap_s
    queue = [
        NextPrint(
            run.run_id,
            run.duration_s,
            not_before=0 if run.starts_at is None else to_seconds(run.starts_at),
        )
        for run in timed
    ]
    schedule = make_schedule(following.calendar, Bed(free_from=first), queue, swap_s)

    return tuple(following.visit(one) for one in schedule.visits)
