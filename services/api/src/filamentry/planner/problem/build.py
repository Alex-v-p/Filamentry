"""The only way into the engine, for proposals, previews, nights and start now."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.imports.contracts import EstimateState
from filamentry.planner import plan_store, preferences
from filamentry.planner.contracts import PlannerDate, PlannerValues
from filamentry.planner.engine.calendar import Calendar, to_instant, to_seconds
from filamentry.planner.engine.reserve import channel_need, reserve_grams
from filamentry.planner.engine.types import (
    AcceptedPlace,
    ActiveRun,
    Allowances,
    Budget,
    ChannelNeed,
    CompletedRun,
    Deadline,
    Dependency,
    FilamentMatch,
    FitGate,
    LoadedSlot,
    PlacePin,
    PlanningProblem,
    Printer,
    ReservePolicy,
    Rules,
    Run,
    Spool,
    SpoolPin,
)
from filamentry.planner.plan_contracts import (
    CalculationOutcome,
    DraftKind,
    LeftOut,
    LeftOutBy,
    NightSwitches,
    PlanLeftOutReason,
    StoredPlan,
)
from filamentry.planner.problem.bed import Bed, look_at_bed
from filamentry.planner.problem.book import Book, BookReader, RunInBook
from filamentry.planner.problem.figures import FiguresReader, RunFigures
from filamentry.planner.problem.hours import dates_from, hours_for_engine
from filamentry.planner.problem.shelf_for_engine import (
    engine_spool,
    material_for_engine,
    spools_in_use,
)
from filamentry.planner.problem.wishes import Wishes, current_wishes, draft_version
from filamentry.planner.schemas_draft import (
    DraftChange,
    FilamentChange,
    PinChange,
    ProjectFirstChange,
    SpoolChange,
    field_of,
)
from filamentry.planner.setting_rules import has_swap_hours
from filamentry.planner.stored_dates import local_now
from filamentry.printer import service as printer
from filamentry.printer.contracts import SourceState
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotContent, SlotKind, SlotStates, SpoolStock
from filamentry.spools.planning_stock import PlanningStock, stock_for_plan

PRINTER_ID = "printer"
# No spool has this, so a rule about a value that nobody knows never matches.
_NO_SPOOL = "no-such-spool"
_HUNDRED = Decimal(100)
# The owner can be away for a while when a print ends.
_DAYS_TO_TAKE_OFF = 60


@dataclass(frozen=True)
class PlanQuestion:
    """The question for the engine, with everything that is needed to understand its answer."""

    problem: PlanningProblem
    now: datetime
    book: Book
    figures: Mapping[UUID, RunFigures]
    bed: Bed
    source: SourceState
    accepted: StoredPlan | None
    settings: PlannerValues
    settings_version: int
    night_switches: NightSwitches | None
    dates: tuple[PlannerDate, ...]
    wishes: Wishes
    draft_version: int
    spools: Mapping[UUID, SpoolStock]
    # Every spool that was looked at, also those that no plate can use.
    stock: Mapping[UUID, PlanningStock]
    slots: SlotStates
    # Open prints that didn't go to the engine: they wait for the fit of one that is left out.
    left_out: Mapping[UUID, LeftOut]
    # Of the accepted plan: printed, printing, or of a project that isn't open any more.
    over: frozenset[UUID]
    # How many places of the accepted plan started prints take, also those of finished projects.
    # The page counts them, and the engine doesn't.
    started_places: int

    @property
    def why_not(self) -> CalculationOutcome | None:
        """Why there is nothing to calculate. None: go on."""
        if not has_swap_hours(self.settings):
            return CalculationOutcome.NO_HOURS

        if self.bed.end_is_unknown:
            return CalculationOutcome.END_UNKNOWN

        return None if self.book.open_runs else CalculationOutcome.NOTHING_TO_PLAN

    def off_bed_after(self, ends_at: datetime | None) -> datetime | None:
        """The first moment that a print which ends then can be taken off."""
        if ends_at is None:
            return None

        first_day = ends_at.date() - timedelta(days=1)
        calendar = Calendar(self.problem.hours, first_day, _DAYS_TO_TAKE_OFF)
        swap = calendar.attended.fit(to_seconds(ends_at), self.settings.swap_time_s)

        return None if swap is None else to_instant(swap.begin)


def build_problem(
    session: Session,
    moment: datetime,
    *,
    changes: Sequence[DraftChange] = (),
    settings: PlannerValues | None = None,
    night_switches: NightSwitches | None = None,
) -> PlanningProblem:
    """The accepted plan plus the whole draft, plus ``changes`` that aren't stored.

    ``settings`` None: the saved ones. The identifiers in the problem are those of the planned
    prints and spools. ``Rules.leftovers_first`` comes from ``preferences.leftovers_go_first`` with
    the ``settings_version`` of the accepted plan.
    """
    return ask(
        session, moment, changes=changes, settings=settings, night_switches=night_switches
    ).problem


def planner_now(session: Session) -> datetime:
    return printer.source_state(session).now


def ask(
    session: Session,
    moment: datetime,
    *,
    changes: Sequence[DraftChange] = (),
    settings: PlannerValues | None = None,
    night_switches: NightSwitches | None = None,
    misfits: Mapping[UUID, datetime | None] | None = None,
    in_order_of: StoredPlan | None = None,
    budget: Budget | None = None,
    for_queue: bool = False,
) -> PlanQuestion:
    """``misfits``: tests that don't fit by an answer that isn't saved, each with the moment that
    its new version is ready. ``in_order_of``: an earlier version to stay near, in the place of the
    accepted plan."""
    accepted = plan_store.accepted_plan(session)
    wishes = _with_first_project(current_wishes(session, accepted), accepted).with_changes(changes)
    source = printer.source_state(session)
    saved = preferences.get_preferences(session)
    values = settings or saved
    book = BookReader(
        session,
        wishes,
        misfits=misfits,
        for_schedule=not for_queue,
        planned_estimates=(
            {} if accepted is None else {run.run_id: run.estimate_id for run in accepted.runs}
        ),
    ).read()
    on_shelf = spools_in_use(session)
    dates = tuple(dates_from(session, local_now(session).date()))
    printed = _printed(session, accepted)
    stock = _stock_of(session, book, accepted, on_shelf, printed)
    builder = _Builder(
        now=moment,
        book=book,
        figures=FiguresReader(session, book, wishes, on_shelf).read(),
        bed=look_at_bed(session, moment, source),
        accepted=accepted,
        in_order_of=in_order_of or accepted,
        printed=printed,
        settings=values,
        switches=night_switches,
        wishes=wishes,
        spools=on_shelf,
        stock=stock,
        slots=spools.slot_states(session, source.slots_id, source.channels),
        leftovers_first=_leftovers_go_first(session, saved, values, accepted),
    )
    problem = replace(
        builder.problem(), hours=hours_for_engine(values, dates), budget=budget or Budget()
    )

    return PlanQuestion(
        problem=problem,
        now=moment,
        book=book,
        figures=builder.figures,
        bed=builder.bed,
        source=source,
        accepted=accepted,
        settings=values,
        settings_version=saved.version,
        night_switches=night_switches,
        dates=dates,
        wishes=wishes,
        draft_version=draft_version(session),
        spools=on_shelf,
        stock=stock,
        slots=builder.slots,
        left_out=builder.left_out,
        over=printed | _of_closed_projects(book, accepted),
        started_places=builder.started_places,
    )


def _printed(session: Session, accepted: StoredPlan | None) -> frozenset[UUID]:
    """The prints of the accepted plan that began, whatever became of them."""
    if accepted is None:
        return frozenset()

    found = printer.attempts_for_runs(session, [run.run_id for run in accepted.runs])

    return frozenset(one.planned_run_id for one in found if one.planned_run_id is not None)


def _of_closed_projects(book: Book, accepted: StoredPlan | None) -> frozenset[UUID]:
    """Finished or stopped, without what the book still prints for a finished one."""
    still_open = {one.project_id for one in book.projects.values() if not one.is_finished}

    return frozenset(
        run.run_id
        for run in (() if accepted is None else accepted.runs)
        if run.project_id is not None
        and run.project_id not in still_open
        and run.run_id not in book.runs
    )


def _with_first_project(wishes: Wishes, accepted: StoredPlan | None) -> Wishes:
    """ "Print this one first" stays with the plan until another order is chosen."""
    if accepted is None or accepted.first_project_id is None:
        return wishes

    first = ProjectFirstChange(kind=DraftKind.PROJECT_FIRST, project_id=accepted.first_project_id)

    return Wishes([first]).with_changes(wishes.all())


def _leftovers_go_first(
    session: Session, saved: PlannerValues, values: PlannerValues, accepted: StoredPlan | None
) -> bool:
    if accepted is None or not values.avoid_leftovers:
        return False

    # Switched on in a preview: that is what saving it would do.
    if not saved.avoid_leftovers:
        return True

    return preferences.leftovers_go_first(session, accepted.made_with.settings_version)


def _stock_of(
    session: Session,
    book: Book,
    accepted: StoredPlan | None,
    on_shelf: Mapping[UUID, SpoolStock],
    printed: frozenset[UUID],
) -> dict[UUID, PlanningStock]:
    """Of the spools of the kinds that the plates may use. A new plan takes the place of the
    accepted one, so whatever hasn't started gives back what it holds."""
    started = {run.run_id for run in book.started_runs}
    planned = {run.run_id for run in book.runs.values() if run.is_open}
    leaving = {
        run.run_id
        for run in (() if accepted is None else accepted.runs)
        if run.place is not None and not run.had_started
    }
    leaving -= started | planned | printed

    kinds = {run.is_demo for run in book.runs.values()}
    found = stock_for_plan(session, planned_runs=planned | leaving)

    return {
        spool_id: one
        for spool_id, one in found.items()
        if spool_id in on_shelf and on_shelf[spool_id].simulated in kinds
    }


@dataclass(frozen=True)
class _SpoolWish:
    """A spool that the owner chose earlier for one colour of a print."""

    key: tuple[UUID, int]
    spool_id: UUID
    needed_g: Decimal
    is_new: bool  # the print doesn't hold enough there already


class _Builder:
    def __init__(
        self,
        *,
        now: datetime,
        book: Book,
        figures: Mapping[UUID, RunFigures],
        bed: Bed,
        accepted: StoredPlan | None,
        in_order_of: StoredPlan | None,
        printed: frozenset[UUID],
        settings: PlannerValues,
        switches: NightSwitches | None,
        wishes: Wishes,
        spools: Mapping[UUID, SpoolStock],
        stock: Mapping[UUID, PlanningStock],
        slots: SlotStates,
        leftovers_first: bool,
    ) -> None:
        self.now = now
        self.book = book
        self.figures = figures
        self.bed = bed
        self.accepted = accepted
        self.in_order_of = in_order_of
        self.printed = printed
        self.settings = settings
        self.switches = switches
        self.wishes = wishes
        self.spools = spools
        self.stock = stock
        self.slots = slots
        self.leftovers_first = leftovers_first
        self.policy = reserve_policy(settings)
        self.left_out = self._waiting_for_what_is_left_out()
        self.runs = sorted(
            (run for run in book.open_runs if run.run_id not in self.left_out), key=self._rank_of
        )
        self.run_ids = {run.run_id for run in self.runs}

    def problem(self) -> PlanningProblem:
        engine_spools = self._spools()
        known = {spool.id for spool in engine_spools}
        active = self._active()
        completed = self._completed(active)
        # What an order or a fit check may name.
        named = self.run_ids | {UUID(run.run_id) for run in active}
        named |= {UUID(run.run_id) for run in completed}
        first = self.book.first_project_id

        return PlanningProblem(
            as_of=self.now,
            runs=tuple(self._run(run, rank, known) for rank, run in enumerate(self.runs)),
            spools=engine_spools,
            printers=(self._printer(known),),
            hours=hours_for_engine(self.settings, ()),
            dependencies=tuple(
                Dependency(str(before), str(after))
                for before, after in self.book.order
                if before in named and after in self.run_ids
            ),
            gates=tuple(
                FitGate(
                    id=str(check.test_run_id),
                    label=str(check.test_run_id),
                    tests=(str(check.test_run_id),),
                    dependents=tuple(
                        str(run_id) for run_id in check.waiting_run_ids if run_id in self.run_ids
                    ),
                )
                for check in self.book.fit_checks
                if check.test_run_id in named and self.run_ids & set(check.waiting_run_ids)
            ),
            completed=completed,
            active=active,
            spool_pins=self._spool_pins(known),
            place_pins=self._place_pins(),
            first_run_ids=tuple(
                str(run.run_id)
                for run in self.runs
                if first is not None and run.project_id == first
            ),
            accepted=self._accepted_places(),
            deadlines=self._deadlines(active),
            allowances=Allowances(
                handling_s=self.settings.swap_time_s, swap_before_every_start=True
            ),
            rules=self._rules(),
            reserve=self.policy,
        )

    # --- Who takes part ------------------------------------------------------------------------

    def _waiting_for_what_is_left_out(self) -> dict[UUID, LeftOut]:
        """A plate that waits for the fit check of a plate that is left out is left out too. So is
        one that waits for a second try that can't be planned yet."""
        gone = {run.run_id for run in self.book.runs.values() if run.is_open and run.is_left_out}
        gone |= {check.test_run_id for check in self.book.fit_checks if not check.can_be_checked}
        waiting: dict[UUID, LeftOut] = {}
        grew = True

        while grew:
            grew = False

            for before, after in self.book.order:
                if before in gone and after not in gone:
                    gone.add(after)
                    waiting[after] = LeftOut(
                        LeftOutBy.PLANNER,
                        PlanLeftOutReason.WAITS_FOR_PLATE,
                        waits_for_run_id=before,
                    )
                    grew = True

            for check in self.book.fit_checks:
                if check.test_run_id not in gone:
                    continue

                for run_id in check.waiting_run_ids:
                    if run_id not in gone:
                        gone.add(run_id)
                        waiting[run_id] = LeftOut(
                            LeftOutBy.PLANNER,
                            PlanLeftOutReason.WAITS_FOR_PLATE,
                            waits_for_run_id=check.test_run_id,
                        )
                        grew = True

        return waiting

    def _rank_of(
        self, run: RunInBook
    ) -> tuple[tuple[int, int, str], bool, bool, float, str, int, int, str]:
        """Lower plate numbers first; the same number: the project that goes first, then the
        oldest (D5, "Order of what counts")."""
        plate = self.book.plates.get(run.plate_id)
        number = "" if plate is None else plate.slicer_plate_id
        project = None if run.project_id is None else self.book.projects[run.project_id]

        return (
            (0, int(number), "") if number.isdecimal() else (1, 0, number),
            project is None or project.project_id != self.book.first_project_id,
            project is None,
            0.0 if project is None else project.created_at.timestamp(),
            str(run.project_id),
            run.copy_number,
            run.try_number,
            str(run.run_id),
        )

    # --- One print -----------------------------------------------------------------------------

    def _run(self, run: RunInBook, rank: int, known: set[str]) -> Run:
        figures = self.figures[run.run_id]
        plate = self.book.plates.get(run.plate_id)
        pieces = None

        if plate is not None and plate.contents_known and plate.contents:
            pieces = sum(content.copies for content in plate.contents)

        return Run(
            id=str(run.run_id),
            plate_id=str(run.plate_id),
            label=str(run.run_id) if plate is None else plate.name,
            channels=tuple(self._channels(run, figures, known)),
            duration_s=figures.duration_s,
            copy=run.copy_number,
            optional=run.is_optional,
            holds_older_version=figures.state is EstimateState.OLD and figures.holds_older_version,
            pieces=pieces,
            no_overnight_running=self._overnight(run),
            rank=rank,
            not_before=run.not_before,
            waits_for_slice=run.waits_for_slice,
        )

    def _overnight(self, run: RunInBook) -> bool | None:
        """None: as the rules say."""
        if run.overnight == "never":
            return True

        exceptions = () if self.switches is None else self.switches.exception_plate_ids

        return False if run.overnight == "always" or run.plate_id in exceptions else None

    def _channels(self, run: RunInBook, figures: RunFigures, known: set[str]) -> list[ChannelNeed]:
        return [
            replace(
                channel_need(
                    one.channel,
                    material_for_engine(one.material, is_demo=run.is_demo),
                    one.colour_name,
                    one.grams,
                    policy=self.policy,
                ),
                only=self._only(run, one.channel, known),
                other_colours=self._other_colours(run, one.material, one.colour_name),
            )
            for one in figures.channels
        ]

    def _only(self, run: RunInBook, channel: int, known: set[str]) -> FilamentMatch | None:
        chosen = self.wishes.get(SpoolChange, run.run_id, channel)

        # It is used up, or of the other kind. The owner chose it, so no other takes its place.
        if chosen is not None and chosen.spool_id is not None and str(chosen.spool_id) not in known:
            return FilamentMatch(spool_id=_NO_SPOOL)

        rule = self.book.filament_rules.get((run.run_id, channel))

        return None if rule is None else self._match_of(rule)

    def _match_of(self, rule: FilamentChange) -> FilamentMatch | None:
        if rule.always_spool_id is not None:
            return FilamentMatch(spool_id=str(rule.always_spool_id))

        if rule.like_spool_id is None or not rule.same:
            return None

        like = self.spools.get(rule.like_spool_id)
        wanted = {name: None if like is None else getattr(like, name) for name in rule.same}

        if None in wanted.values():
            return FilamentMatch(spool_id=_NO_SPOOL)

        return FilamentMatch(**wanted)

    def _other_colours(
        self, run: RunInBook, material: str | None, colour: str | None
    ) -> tuple[str, ...] | None:
        """The colours that every part on the plate accepts besides its own."""
        plate = self.book.plates.get(run.plate_id)

        if plate is None or run.project_id is None:
            return ()

        accepted: set[str] | None = None

        for content in plate.contents:
            part_id = self.book.part_of.get(content.revision_id)
            lists = self.book.projects[run.project_id].accepted_colours
            colours = None if part_id is None else lists.get(part_id)

            if colours is None:
                continue

            names = {
                name
                for of_material, name in colours
                if material is None or of_material.casefold() == material.casefold()
            }
            accepted = names if accepted is None else accepted & names

        if accepted is None:
            return None

        return tuple(sorted(name for name in accepted if name != colour))

    # --- Spools and slots ----------------------------------------------------------------------

    def _spools(self) -> tuple[Spool, ...]:
        return tuple(
            engine_spool(self.spools[spool_id], one, planned=self.run_ids, now=self.now)
            for spool_id, one in sorted(self.stock.items())
        )

    def _printer(self, known: set[str]) -> Printer:
        feeders = [
            place
            for place in self.slots.slots
            if place.slot_kind is SlotKind.FEEDER and place.channel is not None
        ]
        # A spool on the holder isn't planned with, so it counts as not loaded (D5).
        highest = max((place.channel or 0 for place in feeders), default=0)

        return Printer(
            id=PRINTER_ID,
            label=PRINTER_ID,
            channel_count=max(highest, printer.FEWEST_SLOTS),
            loaded=tuple(
                LoadedSlot(place.channel, str(place.spool_id))
                for place in feeders
                if place.channel is not None
                and place.content is SlotContent.SPOOL
                and place.spool_id is not None
                and str(place.spool_id) in known
            ),
            swap_before_first=True,
        )

    def _spool_pins(self, known: set[str]) -> tuple[SpoolPin, ...]:
        pins: dict[tuple[UUID, int], SpoolPin] = {}
        wishes: list[_SpoolWish] = []

        for run in self.runs:
            for channel in self.figures[run.run_id].channels:
                key = (run.run_id, channel.channel)
                chosen = self.wishes.get(SpoolChange, *key)

                if chosen is not None:
                    if chosen.spool_id is not None and str(chosen.spool_id) in known:
                        pins[key] = SpoolPin(str(key[0]), key[1], str(chosen.spool_id))

                    continue

                # Chosen earlier: a wish, so only while that spool has room for it.
                wish = [one for one in run.chosen_spools if one.channel == channel.channel]
                needed = reserve_grams(channel.grams, self.policy)

                if wish and str(wish[0].spool_id) in known and needed is not None:
                    spool_id = wish[0].spool_id
                    is_new = not self._had(*key, spool_id, needed)
                    wishes.append(_SpoolWish(key, spool_id, needed, is_new))

        for one in self._wishes_with_room(wishes):
            pins[one.key] = SpoolPin(str(one.key[0]), one.key[1], str(one.spool_id))

        return tuple(pins.values())

    def _wishes_with_room(self, wishes: list[_SpoolWish]) -> list[_SpoolWish]:
        """What a plate holds already goes before what would be new on the spool."""
        available = {spool_id: one.available_g for spool_id, one in self.stock.items()}
        for_new = {spool_id: one.new_g for spool_id, one in self.stock.items()}
        found: list[_SpoolWish] = []

        for wish in sorted(wishes, key=lambda one: one.is_new):
            available_g = available[wish.spool_id]
            new_g = for_new[wish.spool_id]

            # It has to be on the spool, also for a plate that had it: that can weigh less by now.
            if available_g is None or available_g < wish.needed_g:
                continue

            if wish.is_new and new_g is not None:
                if new_g < wish.needed_g:
                    continue

                for_new[wish.spool_id] = new_g - wish.needed_g

            available[wish.spool_id] = available_g - wish.needed_g
            found.append(wish)

        return found

    def _had(self, run_id: UUID, channel: int, spool_id: UUID, needed: Decimal) -> bool:
        return any(
            (line.planned_run_id, line.channel or 1) == (run_id, channel) and line.grams >= needed
            for line in self.stock[spool_id].held
        )

    # --- What happened already -----------------------------------------------------------------

    def _active(self) -> tuple[ActiveRun, ...]:
        """The engine knows one print per printer: the one that keeps it the longest."""
        last = self.bed.last

        if last is None:
            return ()

        return (
            ActiveRun(
                run_id=str(last.planned_run_id or last.attempt_id),
                printer_id=PRINTER_ID,
                finish_at=last.ends_at,
                spool_ids=tuple(str(spool_id) for spool_id in last.spool_ids),
            ),
        )

    def _completed(self, active: tuple[ActiveRun, ...]) -> tuple[CompletedRun, ...]:
        """Tests that are off the printer, and still wait for the owner's answer."""
        printing = {run.run_id for run in active}
        tests = {check.test_run_id for check in self.book.fit_checks if check.can_be_checked}

        return tuple(
            CompletedRun(str(run.run_id), None if run.attempt is None else run.attempt.ended_by)
            for run in self.book.started_runs
            if run.run_id in tests and str(run.run_id) not in printing
        )

    # --- The owner's wishes --------------------------------------------------------------------

    @property
    def started_places(self) -> int:
        if self.accepted is None:
            return len(self.book.started_runs)

        return sum(
            run.place is not None and run.run_id in self.printed for run in self.accepted.runs
        )

    def _place_pins(self) -> tuple[PlacePin, ...]:
        """The engine counts the places over what is still to be printed."""
        return tuple(
            PlacePin(
                str(pin.run_id),
                self._place_kept(pin) or max(pin.place - self.started_places, 1),
            )
            for pin in self.wishes.of_kind(PinChange)
            if pin.place is not None and pin.run_id in self.run_ids
        )

    def _place_kept(self, pin: PinChange) -> int | None:
        """Of a pin that goes on from the accepted plan: its place among the plates of that plan
        that are still to be printed. Its number counted the prints of that moment, also of
        projects that are finished since. None: another place was chosen, or it has none there."""
        if self.accepted is None:
            return None

        stored = self.accepted.draft.get(field_of(pin))

        if stored is None or stored["place"] != pin.place:
            return None

        places = {run.run_id: run.place for run in self.accepted.runs if run.place is not None}
        own = places.get(pin.run_id)

        if own is None:
            return None

        return 1 + sum(place < own for run_id, place in places.items() if run_id in self.run_ids)

    def _accepted_places(self) -> tuple[AcceptedPlace, ...]:
        if self.in_order_of is None:
            return ()

        return tuple(
            AcceptedPlace(
                run_id=str(run.run_id),
                place=run.place,
                spools=tuple(
                    (line.channel, str(line.spool_id))
                    for line in run.lines
                    if line.spool_id is not None
                ),
            )
            for run in self.in_order_of.runs
            if run.place is not None and run.run_id in self.run_ids
        )

    def _deadlines(self, active: tuple[ActiveRun, ...]) -> tuple[Deadline, ...]:
        of_project: defaultdict[UUID, list[str]] = defaultdict(list)
        printing = {run.run_id for run in active}

        for run in self.book.runs.values():
            takes_part = run.run_id in self.run_ids or str(run.run_id) in printing

            if run.project_id is not None and takes_part:
                of_project[run.project_id].append(str(run.run_id))

        return tuple(
            Deadline(
                id=str(project.project_id),
                label=project.name or "",
                run_ids=tuple(sorted(of_project[project.project_id])),
                at=project.deadline_at,
                hard=project.must_meet_deadline,
                at_finish=True,
            )
            for project in self.book.projects.values()
            if project.deadline_at is not None and of_project[project.project_id]
        )

    def _rules(self) -> Rules:
        settings = self.settings
        overnight = settings.prints_may_run_overnight
        avoid_ends = settings.avoid_night_ends

        if self.switches is not None:
            overnight = self.switches.prints_may_run_overnight
            avoid_ends = self.switches.avoid_night_ends

        return Rules(
            no_overnight_running=not overnight,
            # "No swaps while you sleep" is always on.
            no_overnight_swaps=True,
            prefer_daytime_finish=avoid_ends,
            finish_tolerance_s=settings.finish_later_s,
            fewer_loads=settings.fewer_loads,
            avoid_leftovers=settings.avoid_leftovers,
            leftovers_first=self.leftovers_first,
        )


def reserve_policy(settings: PlannerValues) -> ReservePolicy:
    return ReservePolicy(factor=1 + settings.extra_percent / _HUNDRED, fixed_g=settings.extra_g)
