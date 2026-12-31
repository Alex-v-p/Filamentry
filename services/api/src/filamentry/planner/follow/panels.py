"""The one panel above the headline: the first that applies (D5, "Panels").

Each question below has its own function and gives None when it doesn't apply. The words are those
of the boards and of D5, "Copy that isn't on a board".
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import cached_property
from pathlib import PurePath
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select

from filamentry.core.clock import local_timezone
from filamentry.imports.contracts import EstimateState
from filamentry.planner import plan_store, preferences, stored_dates
from filamentry.planner.engine.calendar import Calendar, to_instant, to_seconds
from filamentry.planner.first_moment import operator_hours
from filamentry.planner.follow import print_log
from filamentry.planner.follow.facts import OpenPrint, PlanNow, StartedRun
from filamentry.planner.follow.filament import (
    PlanFilament,
    has_unknown_grams,
    in_plan,
    weighing_key,
)
from filamentry.planner.follow.forecast import end_when_started_at
from filamentry.planner.follow.missed import LateStart, answer_of, late_start
from filamentry.planner.follow.names import Names
from filamentry.planner.follow.reminded_prints import prints_waited_for
from filamentry.planner.follow.risk import is_noted, next_run
from filamentry.planner.follow.rows import name_of_print
from filamentry.planner.follow.times import end_is_tentative, local_day
from filamentry.planner.follow.words import clock_time, day_and_time, length, listed
from filamentry.planner.models import DateRow, ProjectRow
from filamentry.planner.plan_contracts import (
    EndKnownFrom,
    Forecast,
    ForecastRun,
    LeftOutBy,
    MissedVisitAnswer,
    PlanLeftOutReason,
    PlanRun,
    SeenNote,
)
from filamentry.planner.plan_models import DraftChangeRow, ReminderRow
from filamentry.planner.schemas_follow import PanelCode, PanelView
from filamentry.printer import service as printer
from filamentry.printer.contracts import AttemptState, OwnerResult, SourceKind

# The change of the clock is told in the week before it.
_DAYS_BEFORE_CLOCK_CHANGE = 7
# A print that takes a little longer than its estimate is no news.
_LONGER = timedelta(minutes=5)


@dataclass(frozen=True)
class PanelSource:
    """Everything a panel can be about."""

    now: PlanNow
    forecast: Forecast
    calendar: Calendar
    names: Names
    filament: PlanFilament


def panel_of(source: PanelSource) -> PanelView | None:
    # A sample plan beside another source asks nothing.
    if not source.now.is_followed:
        return None

    panels = _Panels(source)

    for question in panels.without_times if source.now.needs_new_plan else panels.in_order:
        panel = question()

        if panel is not None:
            return panel

    return None


@dataclass(frozen=True)
class AgainstRules:
    """The first plate of the accepted plan that the present hours and rules don't allow."""

    run: ForecastRun
    # Its swap falls in days away: without those dates it would fit.
    is_away: bool = False
    # It prints in the sleep hours. False: its swap falls outside the hours.
    is_at_night: bool = False


def first_against_rules(source: PanelSource) -> AgainstRules | None:
    """Whether or not the owner has read the panel about it."""
    # The hours of today say nothing about times on another clock.
    return None if source.now.needs_new_plan else _Panels(source).against_rules()


def _panel(
    code: PanelCode,
    title: str,
    sentences: Sequence[str] = (),
    **others: Any,
) -> PanelView:
    values: dict[str, Any] = {
        "plates": [],
        "spools": [],
        "attempt_id": None,
        "proposal_id": None,
        "planned_at": None,
        "ends_before_at": None,
        "ends_now_at": None,
        "offer": None,
        "facts": {},
    }

    return PanelView(code=code, title=title, sentences=list(sentences), **(values | others))


def _plain(name: str) -> str:
    """The name of a file without its endings, whatever stands between the words."""
    stem = PurePath(name.replace("\\", "/")).name

    for ending in (".gcode.3mf", ".gcode", ".3mf"):
        if stem.lower().endswith(ending):
            stem = stem[: -len(ending)]
            break

    letters = "".join(one if one.isalnum() else " " for one in stem.casefold())

    return " ".join(letters.split())


class _Panels:
    def __init__(self, source: PanelSource) -> None:
        self._now = source.now
        self._session = source.now.session
        self._forecast = source.forecast
        self._calendar = source.calendar
        self._names = source.names
        self._filament = source.filament

    @property
    def in_order(self) -> tuple[Callable[[], PanelView | None], ...]:
        return (
            self._print_failed,
            self._grams_missing,
            self._end_unknown,
            self._print_outside,
            self._hours_broken,
            self._spool_short,
            self._print_unlinked,
            self._new_revision,
            self._estimate_not_current,
            self._new_estimate,
            self._which_spool,
            self._visit_missed,
            self._new_plan_ready,
            self._draft,
            self._figures_to_confirm,
            self._no_old_estimate,
            self._room_in_plan,
            self._not_connected,
            self._reminder,
            self._later_than_planned,
            self._longer_print,
            self._clock_change,
        )

    @property
    def without_times(self) -> tuple[Callable[[], PanelView | None], ...]:
        """For a plan of another source: only what has nothing to do with its times."""
        return (self._print_failed, self._grams_missing, self._new_plan_ready)

    # --- A print that failed ---

    def _print_failed(self) -> PanelView | None:
        """The printer says that it failed, and nobody said yet what it used."""
        for one in self._now.started:
            is_open = one.open_print is not None and not one.attempt.usage_confirmed
            has_failed = one.attempt.state in (AttemptState.FAILED, AttemptState.CANCELLED)

            if not is_open or not has_failed:
                continue

            spool = self._first_spool(one.run)

            return _panel(
                PanelCode.PRINT_FAILED,
                "How much filament did it use?",
                [
                    f"Weigh {spool}, or enter grams. If you don't know, the plan waits for a"
                    " weight before it uses this spool again."
                ],
                plates=[self._names.plate(one.run.run_id)],
                attempt_id=one.attempt.attempt_id,
            )

        return None

    def _grams_missing(self) -> PanelView | None:
        """The owner said that it failed, and not how much it used."""
        for one in self._now.started:
            if not needs_second_try(one) or one.open_print is None:
                continue

            if not has_unknown_grams(one.open_print):
                continue

            spool_ids = [
                spool.spool_id
                for line in one.open_print.print.filaments
                if line.is_confirmed
                for spool in line.spools
            ]
            spools = [self._names.spool(spool_id) for spool_id in dict.fromkeys(spool_ids)]
            who = spools[0].label if spools else "A spool"

            return _panel(
                PanelCode.GRAMS_MISSING,
                f"{who} waits for a weight",
                ["Filament used is unknown. Weigh the spool or enter grams to update stock."],
                plates=[self._names.plate(one.run.run_id)],
                spools=spools,
                attempt_id=one.attempt.attempt_id,
            )

        return None

    # --- The print that runs ---

    def _suggest_link(self, one: OpenPrint) -> list[str]:
        """A filename can suggest a plate. Only the owner can assign the print."""
        if one.print.planned_run_id or one.print.plate_id or not one.print.name:
            return []

        run = next_run(self._now, self._forecast)
        if run is None or (plate := self._now.plates.get(run.plate_id)) is None:
            return []

        names = {_plain(plate.name), _plain(f"{plate.slicer_plate_id} {plate.name}")}
        if _plain(one.print.name) not in names:
            return []
        if is_noted(self._session, SeenNote.PRINT_OUTSIDE, str(one.attempt_id)):
            return []
        if print_log.was_ever_linked(self._session, one.attempt_id):
            return []

        return [f"The filename matches {self._names.name(run.run_id)}. Link it if it’s yours."]

    def _end_unknown(self) -> PanelView | None:
        one = next((one for one in self._now.running if one.ends_at is None), None)

        if one is None:
            return None

        coming = [run.run_id for run in self._forecast.runs if not run.has_started]
        suggestion = self._suggest_link(one)

        return _panel(
            PanelCode.END_UNKNOWN,
            "No clock times until this print ends",
            [
                f"The printer doesn't say when {name_of_print(one)} is done. The order and spools"
                " of your plan still hold.",
                *suggestion,
            ],
            plates=self._names.plates(coming),
            attempt_id=one.attempt_id,
            facts={"filename_match": True} if suggestion else {},
        )

    def _print_outside(self) -> PanelView | None:
        outside = {one.attempt_id for one in self._filament.outside_prints()}

        for one in self._now.running:
            if one.attempt_id not in outside:
                continue

            if is_noted(self._session, SeenNote.PRINT_OUTSIDE, str(one.attempt_id)):
                continue

            is_linked = one.print.plate_id is not None
            code = PanelCode.PRINT_OUTSIDE_LINKED if is_linked else PanelCode.PRINT_OUTSIDE

            return _panel(
                code,
                f"{name_of_print(one)} is printing and isn't in your plan",
                [*self._suggest_link(one), *self._about_outside(one)],
                attempt_id=one.attempt_id,
                ends_now_at=self._forecast.last_print_ends_at,
                facts={**self._unknown_slot(one), "unrelated": not self._suggest_link(one)},
            )

        return None

    def _about_outside(self, one: OpenPrint) -> list[str]:
        sentences = []

        if one.ends_at is not None and one.end_known_from is EndKnownFrom.PRINTER:
            sentences.append(f"Done about {clock_time(one.ends_at)} by the printer's own estimate.")
        elif one.ends_at is not None:
            sentences.append(f"Done about {clock_time(one.ends_at)}.")

        following = self._first_coming

        if following is not None and following.starts_at is not None:
            name = self._names.name(following.run_id)
            sentences.append(f"{name} now starts {day_and_time(following.starts_at)}.")

        if self._forecast.last_print_ends_at is not None:
            end = day_and_time(self._forecast.last_print_ends_at)
            about = "about " if end_is_tentative(self._forecast) else ""
            sentences.append(f"The last print ends {about}{end}.")

        return sentences

    # --- Rules and dates ---

    def _hours_broken(self) -> PanelView | None:
        """The accepted plan never follows new hours by itself, so it can ask you at a wrong
        moment."""
        settings = preferences.get_preferences(self._session)
        key = f"{self._now.plan.plan_id}:{settings.version}"

        if is_noted(self._session, SeenNote.RULE_BROKEN, key):
            return None

        broken = self.against_rules()

        if broken is None:
            return None

        if not broken.is_at_night:
            first_away = broken.run
            moment = first_away.swap_from
            assert moment is not None  # noqa: S101 - only plates with times are looked at

            if broken.is_away:
                return _panel(
                    PanelCode.AWAY,
                    "Your plan needs you while you're away",
                    [f"The first moment is {day_and_time(moment)}."],
                    plates=[self._names.plate(first_away.run_id)],
                    planned_at=moment,
                )

            return self._rule_broken(first_away, f"It needs you {day_and_time(moment)}.")

        name = self._names.name(broken.run.run_id)

        return self._rule_broken(broken.run, f"{name} prints while you sleep.")

    def against_rules(self) -> AgainstRules | None:
        settings = preferences.get_preferences(self._session)
        first_away = self._first_swap_outside(self._hours_now(with_dates=True))

        if first_away is not None:
            # Without the dates it would fit: then the days away are in the way, not a rule.
            is_away = self._first_swap_outside(self._hours_now(with_dates=False)) != first_away

            return AgainstRules(first_away, is_away=is_away)

        at_night = self._first_at_night(prints_overnight=settings.prints_may_run_overnight)

        return None if at_night is None else AgainstRules(at_night, is_at_night=True)

    def _rule_broken(self, one: ForecastRun, sentence: str) -> PanelView:
        return _panel(
            PanelCode.RULE_BROKEN,
            "Your plan doesn't follow your new rules",
            [sentence],
            plates=[self._names.plate(one.run_id)],
            planned_at=one.swap_from,
        )

    def _first_swap_outside(self, hours: Calendar) -> ForecastRun | None:
        for one in self._forecast.runs:
            if one.swap_from is None or one.starts_at is None:
                continue

            if not hours.attended.contains(to_seconds(one.swap_from), to_seconds(one.starts_at)):
                return one

        return None

    def _hours_now(self, *, with_dates: bool) -> Calendar:
        ends = [one.ends_at for one in self._forecast.runs if one.ends_at is not None]
        first_day = local_day(self._now.now)
        day_count = (max([first_day, *(local_day(one) for one in ends)]) - first_day).days + 2
        rows = self._session.scalars(select(DateRow).order_by(DateRow.id)) if with_dates else ()

        return Calendar(
            operator_hours(
                preferences.get_preferences(self._session),
                [stored_dates.date_of(row) for row in rows],
                first_day,
                day_count,
            ),
            first_day,
            day_count,
        )

    def _first_at_night(self, *, prints_overnight: bool) -> ForecastRun | None:
        """A plate that prints in the sleep hours while your rules, or the plate, don't allow it."""
        planned = {run.run_id: run for run in self._now.plan.runs}

        for one in self._forecast.runs:
            if one.has_started or one.starts_at is None or one.ends_at is None:
                continue

            row = self._now.plate_row(planned[one.run_id])
            overnight = "as_rules" if row is None else row.overnight
            may_run = prints_overnight if overnight == "as_rules" else overnight == "always"
            sleep = self._calendar.sleep_during(to_seconds(one.starts_at), to_seconds(one.ends_at))

            if not may_run and sleep is not None:
                return one

        return None

    # --- Filament that falls short ---

    def _spool_short(self) -> PanelView | None:
        # What changes instead is on the proposal: the page has nothing to add beside it.
        if self._proposal_id is not None:
            return None

        for one in self._filament.shortages():
            stock = self._names.stock(one.spool_id)
            key = weighing_key(one.spool_id, stock.measured_at)

            if is_noted(self._session, SeenNote.SHORT_AFTER_WEIGHING, key):
                continue

            at_least = "at least " if one.at_least else ""

            return _panel(
                PanelCode.CHANGE_AFTER_WEIGHING,
                f"{stock.label} is {at_least}{one.short_g:f} g short",
                [f"It is planned for {listed([self._names.name(run) for run in one.run_ids])}."],
                plates=self._names.plates(one.run_ids),
                spools=[self._names.spool(one.spool_id)],
                facts={
                    "short_g": f"{one.short_g:f}",
                    "at_least": one.at_least,
                    # Names the weighing, for "Keep my plan".
                    "weighed_at": (
                        None if stock.measured_at is None else stock.measured_at.isoformat()
                    ),
                },
            )

        return None

    def _print_unlinked(self) -> PanelView | None:
        for run, line in self._filament.without_filament():
            if line.spool_id is None or line.reserved_g is None:
                continue

            name = self._names.name(run.run_id)
            spool = self._names.spool(line.spool_id)
            used_by = self._filament.used_by(line.spool_id)
            shown: dict[str, Any] = {
                "plates": [self._names.plate(run.run_id)],
                "spools": [spool],
            }

            if used_by is not None:
                return _panel(
                    PanelCode.PRINT_UNLINKED,
                    f"{name} has no filament reserved",
                    [f"{spool.label} is in use by {name_of_print(used_by)}."],
                    **shown,
                )

            room = self._filament.free[line.spool_id].new_plates_g
            short_g = None if room is None else self._filament.short_of(line.reserved_g, room)

            if short_g is None or short_g <= 0:
                return _panel(PanelCode.PRINT_UNLINKED, f"{name} has no filament reserved", **shown)

            return _panel(
                PanelCode.PRINT_UNLINKED,
                f"{name} is {short_g:f} g short on {spool.label}",
                facts={"short_g": f"{short_g:f}"},
                **shown,
            )

        return None

    # --- Figures of a plate of the plan ---

    def _new_revision(self) -> PanelView | None:
        run_ids = [
            run.run_id
            for run in self._now.to_print
            if (plate := self._now.plates.get(run.plate_id)) is not None
            and plate.holds_older_version
            and not self._now.may_print_older(run)
        ]

        if not run_ids:
            return None

        return _panel(
            PanelCode.NEW_REVISION,
            f"{listed(self._names.plate(run_ids[0]).part_names)} has a newer version",
            [
                f"{listed([self._names.name(one) for one in run_ids])}"
                f" {'holds' if len(run_ids) == 1 else 'hold'} the older one."
                " It can't be planned until you add a new sliced file, or plan the old version"
                " anyway."
            ],
            plates=self._names.plates(run_ids),
        )

    def _estimate_not_current(self) -> PanelView | None:
        found = [
            (run, plate.state.state)
            for run in self._now.to_print
            if (plate := self._now.plates.get(run.plate_id)) is not None
            and plate.state is not None
            and plate.state.state is not EstimateState.CURRENT
            and not run.is_placeholder
            and not self._now.has_the_figures_of_the_plan(run)
        ]

        if not found:
            return None

        names = [self._names.name(run.run_id) for run, _ in found]
        plates = self._names.plates(run.run_id for run, _ in found)

        if len(found) > 1:
            return _panel(
                PanelCode.ESTIMATE_NOT_CURRENT,
                f"{len(found)} plates have an old estimate",
                [f"{listed(names)}."],
                plates=plates,
            )

        [(run, state)] = found
        grams = self._held_in_words(run)

        if state is EstimateState.NOT_CONFIRMED:
            return _panel(
                PanelCode.ESTIMATE_NOT_CURRENT,
                f"{names[0]} has an estimate you haven't confirmed",
                [f"{grams}, but may be wrong. Confirm the estimate before you print it."],
                plates=plates,
                facts={"state": state},
            )

        return _panel(
            PanelCode.ESTIMATE_NOT_CURRENT,
            f"{names[0]} has an old estimate",
            [f"{grams}, but may be wrong. Slice it again before you print it."],
            plates=plates,
            facts={"state": state},
        )

    def _held_in_words(self, run: PlanRun) -> str:
        """``Its 49 g stay held``. Two colours are never added up."""
        amounts = [
            f"{held:f} g"
            for line in run.lines
            if (held := self._filament.held_g(run.run_id, line)) is not None
        ]

        return f"Its {listed(amounts)} stay held" if amounts else "Its place stays"

    def _new_estimate(self) -> PanelView | None:
        for run in self._now.to_print:
            plate = self._now.plates.get(run.plate_id)
            is_current = (
                plate is not None
                and plate.state is not None
                and plate.state.state is EstimateState.CURRENT
            )

            if not is_current or run.estimate_id is None:
                continue

            if run.is_placeholder or self._now.has_the_figures_of_the_plan(run):
                continue

            grams = [line.estimate_g for line in run.lines if line.estimate_g is not None]
            old = f", {listed([f'{one:.2f} g' for one in grams])}" if grams else ""

            return _panel(
                PanelCode.NEW_ESTIMATE,
                f"{self._names.name(run.run_id)} was sliced again after this plan",
                [
                    f"The plan still uses the old estimate{old}. The new one may need more time"
                    " or filament."
                ],
                plates=[self._names.plate(run.run_id)],
            )

        return None

    # --- Which spool ---

    def _which_spool(self) -> PanelView | None:
        for one in self._now.open_prints:
            facts = self._unknown_slot(one)

            if not facts:
                continue

            slot = facts["slot"]

            return _panel(
                PanelCode.WHICH_SPOOL,
                "Which spool does it print from?"
                if slot is None
                else f"Which spool is in slot {slot}?",
                attempt_id=one.attempt_id,
                spools=[self._names.spool(UUID(spool_id)) for spool_id in facts["spool_ids"]],
                facts=facts,
            )

        return None

    def _unknown_slot(self, one: OpenPrint) -> dict[str, Any]:
        """The first colour of which nobody knows the spool."""
        for line in one.print.filaments:
            may_be = [spool.spool_id for spool in line.spools if not spool.is_certain]

            if may_be and not line.is_confirmed:
                return {"slot": line.channel, "spool_ids": [str(spool_id) for spool_id in may_be]}

        return {}

    # --- A visit that was missed ---

    @cached_property
    def _late(self) -> LateStart | None:
        return late_start(self._now, self._forecast, self._calendar)

    def _visit_missed(self) -> PanelView | None:
        late = self._late

        if late is None or not late.is_missed:
            return None

        answer = answer_of(self._now, late)

        if answer in (MissedVisitAnswer.SEEN, MissedVisitAnswer.STARTED):
            return None

        name = self._names.name(late.run.run_id)
        shown: dict[str, Any] = {
            "plates": [self._names.plate(late.run.run_id)],
            "planned_at": late.planned_at,
        }

        if answer is None and not is_connected(self._now):
            return _panel(
                PanelCode.DID_IT_START,
                f"No start recorded for {name} at {day_and_time(late.planned_at)}.",
                ["The schedule assumes it has not started yet."],
                **shown,
            )

        before, after = self._end_before(late), self._forecast.last_print_ends_at
        allowed = timedelta(seconds=self._now.plan.made_with.settings.finish_later_s)

        # A small delay is only information.
        if before is not None and after is not None and after - before <= allowed:
            return None

        sentences = []

        if late.run.starts_at is not None:
            sentences.append(f"It can start {day_and_time(late.run.starts_at)}.")

        if before is not None and after is not None:
            sentences.append(
                f"The last print ends {day_and_time(after)} instead of {day_and_time(before)}."
            )

        return _panel(
            PanelCode.VISIT_MISSED,
            f"{name} didn't start {day_and_time(late.planned_at)}",
            sentences,
            ends_before_at=before,
            ends_now_at=after,
            **shown,
        )

    def _end_before(self, late: LateStart) -> datetime | None:
        """The end of the plan, had the plate started at that visit."""
        return end_when_started_at(self._now, late.planned_at)

    # --- Proposals and the draft ---

    @cached_property
    def _proposal_id(self) -> UUID | None:
        proposal = plan_store.open_proposal(self._session)

        return None if proposal is None else proposal.plan_id

    def _new_plan_ready(self) -> PanelView | None:
        if self._proposal_id is None:
            return None

        return _panel(
            PanelCode.NEW_PLAN_READY, "A new plan is ready", proposal_id=self._proposal_id
        )

    def _draft(self) -> PanelView | None:
        changes = draft_changes(self._now)

        if changes == 0:
            return None

        return _panel(
            PanelCode.DRAFT,
            f"{changes} change{'' if changes == 1 else 's'} not in your plan",
            facts={"changes": changes},
        )

    # --- Figures of plates outside the plan ---

    def _figures_to_confirm(self) -> PanelView | None:
        run_ids = [
            run.run_id
            for run in self._now.plan.runs
            if run.place is None
            and (plate := self._now.plates.get(run.plate_id)) is not None
            and plate.state is not None
            and plate.state.state is EstimateState.NOT_CONFIRMED
            and not self._is_left_out_by_owner(run)
        ]

        if not run_ids:
            return None

        title = (
            f"{self._names.name(run_ids[0])} isn't planned yet"
            if len(run_ids) == 1
            else f"{len(run_ids)} plates aren't planned yet"
        )

        return _panel(
            PanelCode.FIGURES_TO_CONFIRM,
            title,
            ["Shape not checked. Confirm the estimate."],
            plates=self._names.plates(run_ids),
        )

    def _no_old_estimate(self) -> PanelView | None:
        for run in self._now.to_print:
            if run.duration_s is None and self._now.waits_for_slice(run):
                return _panel(
                    PanelCode.NO_OLD_ESTIMATE,
                    f"Add the new slice of {self._names.name(run.run_id)}",
                    ["No old estimate. Its times and those of the plates after it are unknown."],
                    plates=[self._names.plate(run.run_id)],
                )

        return None

    # --- Room ---

    def _room_in_plan(self) -> PanelView | None:
        found = runs_with_room(self._now, self._filament)

        if not found:
            return None

        name = self._names.name(found[0].run_id)
        plate = self._now.plates[found[0].plate_id]
        waste = " without colour-change waste" if plate.colour_change_waste else ""

        return _panel(
            PanelCode.ROOM_IN_PLAN,
            "There is room in your plan",
            [f"{name} fits{waste}."],
            plates=[self._names.plate(found[0].run_id)],
        )

    # --- The printer, reminders and information ---

    def _not_connected(self) -> PanelView | None:
        if is_connected(self._now):
            return None

        return _panel(
            PanelCode.NOT_CONNECTED,
            "Planning works without the printer",
            [
                "Filamentry can't see what is printing, so live progress is unknown. Mark plates"
                " as started and done yourself."
            ],
        )

    def _reminder(self) -> PanelView | None:
        row = self._session.scalars(
            select(ReminderRow)
            .where(ReminderRow.raised_at.is_not(None), ReminderRow.done_at.is_(None))
            .order_by(ReminderRow.raised_at, ReminderRow.id)
            .limit(1)
        ).first()

        if row is None:
            return None

        spool = self._names.spool(row.spool_id)

        return _panel(
            PanelCode.REMINDER,
            f"Weigh {spool.label}{'' if spool.code is None else f' {spool.code}'} now",
            spools=[spool],
            attempt_id=prints_waited_for(self._session, [row]).get(row.id),
        )

    def _later_than_planned(self) -> PanelView | None:
        if self._late is not None:
            run_id, planned_at = self._late.run.run_id, self._late.planned_at
            starts_at = self._late.run.starts_at
            verb = "starts"
        else:
            # Gone at the next visit, so only about the print that runs.
            running = {one.print.planned_run_id for one in self._now.running}
            started = next((one for one in self._now.started if one.run.run_id in running), None)

            if started is None or started.run.starts_at is None or started.starts_at is None:
                return None

            run_id, planned_at = started.run.run_id, started.run.starts_at
            starts_at = started.starts_at
            verb = "started"

        if starts_at is None or starts_at - planned_at < timedelta(minutes=1):
            return None

        late_by = length(int((starts_at - planned_at).total_seconds()))

        return _panel(
            PanelCode.LATER_THAN_PLANNED,
            f"{self._names.name(run_id)} {verb} {late_by} late",
            ["The times are updated. Order and spools are the same, so there's nothing to accept."],
            plates=[self._names.plate(run_id)],
            planned_at=planned_at,
            ends_before_at=self._now.plan.totals.last_print_ends_at,
            ends_now_at=self._forecast.last_print_ends_at,
        )

    def _longer_print(self) -> PanelView | None:
        """The printer says that it takes longer than the plan had, and you aren't there then."""
        for one in in_plan(self._now, self._now.running):
            run_id = one.print.planned_run_id
            run = next(run for run in self._now.plan.runs if run.run_id == run_id)

            if one.end_known_from is not EndKnownFrom.PRINTER or one.ends_at is None:
                continue

            if run.duration_s is None or one.started_at is None:
                continue

            planned_end = one.started_at + timedelta(seconds=run.duration_s)
            off_bed = self._calendar.attended.fit(
                to_seconds(one.ends_at), self._now.plan.made_with.settings.swap_time_s
            )

            if one.ends_at - planned_end < _LONGER or off_bed is None:
                continue

            taken_off_at = to_instant(off_bed.begin)

            if taken_off_at <= one.ends_at:
                continue

            return _panel(
                PanelCode.LONGER_PRINT,
                f"{self._names.name(run.run_id)} ends {day_and_time(one.ends_at)}",
                [
                    f"You can take it off from {clock_time(taken_off_at)}. It waits on the bed"
                    " until then."
                ],
                plates=[self._names.plate(run.run_id)],
                attempt_id=one.attempt_id,
                ends_before_at=planned_end,
                ends_now_at=one.ends_at,
            )

        return None

    def _clock_change(self) -> PanelView | None:
        today = local_day(self._now.now)
        change = next_clock_change(today)

        if change is None:
            return None

        day, is_forward = change
        way = "forward" if is_forward else "back"

        return _panel(
            PanelCode.CLOCK_CHANGE,
            f"The clock goes {way} on {day:%A} {day.day} {day:%B}",
            facts={"day": day.isoformat(), "is_forward": is_forward},
        )

    # --- Shared ---

    def _is_left_out_by_owner(self, run: PlanRun) -> bool:
        row = self._now.rows.get(run.run_id)
        by_plan = run.left_out is not None and run.left_out.by is LeftOutBy.OWNER

        return by_plan or (row is not None and row.is_left_out)

    @property
    def _first_coming(self) -> ForecastRun | None:
        return next((one for one in self._forecast.runs if not one.has_started), None)

    def _first_spool(self, run: PlanRun) -> str:
        spool_id = next((line.spool_id for line in run.lines if line.spool_id is not None), None)

        return "the spool" if spool_id is None else self._names.spool(spool_id).label


def needs_second_try(one: StartedRun) -> bool:
    """The owner said how it went, and a piece of the plate is missing."""
    attempt = one.attempt

    if (
        attempt.owner_result in (None, OwnerResult.UNKNOWN)
        or not attempt.usage_confirmed
        or attempt.state
        in (
            AttemptState.RUNNING,
            AttemptState.ENDED_UNKNOWN,
        )
    ):
        return False

    if attempt.state is not AttemptState.SUCCEEDED:
        return True

    return any(
        content.good is not None and content.good < content.copies for content in attempt.contents
    )


def runs_with_room(now: PlanNow, filament: PlanFilament) -> list[PlanRun]:
    """Plates the planner left out for lack of filament, which fit now. Once per plate."""
    return [
        run
        for run in now.plan.runs
        if run.place is None
        and run.run_id not in now.attempts
        and now.is_still_wanted(run)
        # A new plan for a finished project only has what the accepted plan prints.
        and (run.project_id is None or now.projects[run.project_id].state == "open")
        and not now.rows[run.run_id].is_left_out
        and run.left_out is not None
        and run.left_out.reason is PlanLeftOutReason.TOO_LITTLE_FILAMENT
        and filament.shortage_of_left_out(run) == 0
        and not is_noted(now.session, SeenNote.ROOM_IN_PLAN, str(run.plate_id))
    ]


def is_connected(now: PlanNow) -> bool:
    """Whether the printer says what it does. A recording always does."""
    if now.source.kind is SourceKind.DEMO:
        return True

    return now.source.kind is SourceKind.OWN and printer.reported_slots(now.session).is_fresh


def draft_changes(now: PlanNow) -> int:
    """Without those of stopped projects, which aren't used."""
    open_projects = select(ProjectRow.id).where(ProjectRow.state == "open")

    return (
        now.session.scalar(
            select(func.count())
            .select_from(DraftChangeRow)
            .where(
                or_(
                    DraftChangeRow.project_id.is_(None),
                    DraftChangeRow.project_id.in_(open_projects),
                )
            )
        )
        or 0
    )


def next_clock_change(today: date) -> tuple[date, bool] | None:
    """The day of a change within a week, and whether the clock goes forward."""
    zone = local_timezone()

    for number in range(_DAYS_BEFORE_CLOCK_CHANGE + 1):
        day = today + timedelta(days=number)
        begins = datetime(day.year, day.month, day.day, tzinfo=zone)
        after = day + timedelta(days=1)
        ends = datetime(after.year, after.month, after.day, tzinfo=zone)
        before_s, after_s = begins.utcoffset(), ends.utcoffset()

        if before_s != after_s and before_s is not None and after_s is not None:
            return day, after_s > before_s

    return None
