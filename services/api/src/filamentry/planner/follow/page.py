"""The planner page."""

from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.planner import plan_store, preferences
from filamentry.planner.explain import plan_views
from filamentry.planner.follow.facts import PlanNow, StartedRun
from filamentry.planner.follow.filament import (
    LITTLE_LEFT_G,
    PlanFilament,
    spools_of,
    whole_grams_free,
)
from filamentry.planner.follow.forecast import calendar_of, forecast_of, print_on_bed
from filamentry.planner.follow.headline import HeadlineFacts, headline_code
from filamentry.planner.follow.names import Names
from filamentry.planner.follow.panels import PanelSource, draft_changes, panel_of
from filamentry.planner.follow.risk import is_noted, next_run, shortages_of_second_try
from filamentry.planner.follow.rows import PlanRows, name_of_print
from filamentry.planner.follow.times import (
    day_views,
    local_day,
    totals_now,
    visit_views,
)
from filamentry.planner.models import ProjectRow
from filamentry.planner.not_built import NotBuiltYetError
from filamentry.planner.plan_contracts import (
    BUSY_STATES,
    CalculationKind,
    CauseCode,
    Forecast,
    PlanRun,
    PlanState,
    RowStatus,
    SeenNote,
    StoredPlan,
)
from filamentry.planner.plan_models import CalculationRow, PlanRow
from filamentry.planner.schemas_follow import (
    FilamentToWeigh,
    HeadlineCode,
    HeadlineView,
    PageState,
    PageView,
    PlanProjectView,
    PlanSpoolView,
    RulesView,
    RunningPrintView,
    ToConfirmView,
)
from filamentry.planner.schemas_plan import PlanSummaryView, TotalsView
from filamentry.printer import service as printer
from filamentry.printer.contracts import SourceKind

# Until ``explain`` writes the whole title of a version.
_TITLES = {
    CauseCode.FIRST_PLAN: "First plan",
    CauseCode.CALCULATED_AGAIN: "Calculated again",
}


def read_page(session: Session) -> PageView:
    plan = plan_store.accepted_plan(session)

    return _without_plan(session) if plan is None else _Page(PlanNow(session, plan)).view()


# --- Without an accepted plan ---------------------------------------------------------------------


def _without_plan(session: Session) -> PageView:
    last = _finished_plan(session)
    has_projects = (
        session.scalar(select(ProjectRow.id).where(ProjectRow.state == "open").limit(1)) is not None
    )
    state = PageState.NOTHING_PLANNED if has_projects else PageState.FIRST_USE

    if last is not None:
        state = PageState.FINISHED

    return PageView(
        state=state,
        now=printer.source_state(session).now,
        is_demo=last is not None and last.is_demo,
        title="" if last is None else _title(PlanNow(session, last)),
        plan=None if last is None else summary_of(session, last),
        headline=None,
        panel=None,
        running=None,
        open_proposal_id=_open_proposal_id(session),
        calculation_id=_busy_calculation(session),
        totals=None if last is None else TotalsView.model_validate(last.totals),
        has_clock_times=False,
        days=[],
        visits=[],
        projects=[],
        to_confirm=None,
        spools=[],
        to_weigh=None,
        rules=_rules(session, None),
        open_fit_checks=0,
        left_out=0 if last is None else sum(run.place is None for run in last.runs),
        draft_changes=0,
    )


def _finished_plan(session: Session) -> StoredPlan | None:
    """The last accepted plan, when it is finished. One that was removed isn't shown again."""
    row = session.execute(
        select(PlanRow.id, PlanRow.state)
        .where(PlanRow.number.is_not(None))
        .order_by(PlanRow.number.desc())
        .limit(1)
    ).one_or_none()

    if row is None or row.state != PlanState.FINISHED:
        return None

    return plan_store.read_plan(session, row.id)


def summary_of(session: Session, plan: StoredPlan) -> PlanSummaryView:
    try:
        return plan_views.summary_of(session, plan)
    except NotBuiltYetError:
        code = plan.causes[0].code if plan.causes else CauseCode.CALCULATED_AGAIN

        return PlanSummaryView(
            plan_id=plan.plan_id,
            number=plan.number,
            title=_TITLES.get(code, _TITLES[CauseCode.CALCULATED_AGAIN]),
            state=plan.state,
            made_at=plan.made_at,
            accepted_at=plan.accepted_at,
            closed_at=plan.closed_at,
            totals=TotalsView.model_validate(plan.totals),
            is_demo=plan.is_demo,
        )


def _title(now: PlanNow) -> str:
    """One project gives its name, several their number."""
    names = Names(now)
    project_ids = list(
        dict.fromkeys(run.project_id for run in now.plan.runs if run.project_id is not None)
    )

    if len(project_ids) == 1:
        return names.project(project_ids[0]) or ""

    if project_ids:
        return f"{len(project_ids)} projects"

    return names.name(now.plan.runs[0].run_id) if now.plan.runs else ""


def _open_proposal_id(session: Session) -> UUID | None:
    return session.scalar(select(PlanRow.id).where(PlanRow.state == PlanState.PROPOSAL))


def _busy_calculation(session: Session) -> UUID | None:
    return session.scalar(
        select(CalculationRow.id).where(
            CalculationRow.kind == CalculationKind.PROPOSAL, CalculationRow.state.in_(BUSY_STATES)
        )
    )


def _rules(session: Session, first_project_name: str | None) -> RulesView:
    settings = preferences.get_preferences(session)

    return RulesView(
        prints_may_run_overnight=settings.prints_may_run_overnight,
        avoid_night_ends=settings.avoid_night_ends,
        fewer_loads=settings.fewer_loads,
        avoid_leftovers=settings.avoid_leftovers,
        finish_later_s=settings.finish_later_s,
        swap_time_s=settings.swap_time_s,
        first_project_name=first_project_name,
    )


# --- The accepted plan ----------------------------------------------------------------------------


class _Page:
    def __init__(self, now: PlanNow) -> None:
        self._now = now
        self._session = now.session
        self._forecast: Forecast = forecast_of(now)
        self._calendar = calendar_of(now)
        self._names = Names(now)
        self._filament = PlanFilament(now)
        self._rows = PlanRows(now, self._forecast, self._names, self._filament)

    def view(self) -> PageView:
        now = self._now
        rows = self._rows.all
        source = PanelSource(now, self._forecast, self._calendar, self._names, self._filament)

        return PageView(
            state=PageState.PLAN,
            now=now.now,
            is_demo=now.plan.is_demo,
            title=_title(now),
            plan=summary_of(self._session, now.plan),
            headline=self._headline() if now.is_followed else None,
            panel=panel_of(source),
            running=self._running(),
            open_proposal_id=_open_proposal_id(self._session),
            calculation_id=_busy_calculation(self._session),
            totals=totals_now(now, self._forecast, self._rows, self._calendar),
            has_clock_times=self._forecast.has_clock_times,
            days=day_views(self._forecast, self._calendar),
            visits=visit_views(now, self._forecast, self._rows),
            projects=self._projects(),
            to_confirm=self._to_confirm() if now.is_followed else None,
            spools=[self._spool(spool_id) for spool_id in self._filament.spool_ids],
            to_weigh=self._to_weigh() if now.is_followed else None,
            rules=_rules(self._session, self._names.project(now.plan.first_project_id)),
            open_fit_checks=len({one.waits_for_fit_of for one in self._forecast.runs} - {None}),
            left_out=sum(row.place is None for row in rows),
            draft_changes=draft_changes(now),
        )

    # --- The line that says what to do ---

    def _headline(self) -> HeadlineView:
        now, forecast = self._now, self._forecast
        visit = forecast.visits[0] if forecast.visits else None
        needed_at = None if visit is None else visit.first_action_at
        on_bed = print_on_bed(now)
        following = next_run(now, forecast)
        code = headline_code(
            HeadlineFacts(
                now=now.now,
                today=local_day(now.now),
                bed_is_empty=on_bed is None,
                bed_is_uncertain=self._bed_is_uncertain(),
                has_clock_times=forecast.has_clock_times,
                to_print=sum(not one.has_started for one in forecast.runs),
                next_waits_for_slice=following is not None and now.waits_for_slice(following),
                needed_at=needed_at,
                needed_on=None if needed_at is None else local_day(needed_at),
            )
        )
        starts = visit.starts[0] if visit is not None and visit.starts else None
        first = next((one for one in forecast.runs if one.run_id == starts), None)
        latest = forecast.latest_arrival_at

        return HeadlineView(
            code=code,
            at=needed_at,
            is_tentative=first is not None and first.starts_tentative,
            starts=self._names.plate_if_planned(
                following.run_id
                if code is HeadlineCode.ADD_SLICE and following is not None
                else starts
            ),
            takes_off=(
                None
                if on_bed is None
                else self._names.plate_if_planned(on_bed.print.planned_run_id)
            ),
            latest_arrival_at=latest,
            be_on_time=starts is not None and latest is None,
            risky_plate=(
                None
                if following is None or not self._is_risky(following)
                else self._names.plate(following.run_id)
            ),
        )

    def _bed_is_uncertain(self) -> bool:
        """Contact was lost, or no print is known: somebody has to look."""
        source = self._now.source
        last = printer.last_ended_print(self._session, simulated=source.kind is SourceKind.DEMO)

        if last is None and not self._now.started:
            return True

        if source.kind is not SourceKind.OWN:
            return False

        reported = printer.reported_slots(self._session)

        return reported.observed_at is not None and not reported.is_fresh

    def _is_risky(self, run: PlanRun) -> bool:
        return bool(shortages_of_second_try(run, self._names, self._filament)) and not is_noted(
            self._session, SeenNote.RETRY_RISK, str(run.run_id)
        )

    # --- Prints ---

    def _running(self) -> RunningPrintView | None:
        if not self._now.running:
            return None

        one = self._now.running[-1]

        return RunningPrintView(
            attempt_id=one.attempt_id,
            plate=self._names.plate_if_planned(one.print.planned_run_id),
            name=one.print.name,
            started_at=one.started_at,
            ends_at=one.ends_at,
            end_known_from=one.end_known_from,
            progress_pct=one.progress_pct,
        )

    def _to_confirm(self) -> ToConfirmView | None:
        by_run = self._rows.by_run
        waiting = [
            one
            for one in self._now.started
            if by_run[one.run.run_id].status is RowStatus.TO_CONFIRM
        ]

        if not waiting:
            return None

        if len(waiting) > 1:
            return ToConfirmView(
                prints=len(waiting), attempt_id=None, plate=None, free_after_g=None, spool=None
            )

        [one] = waiting
        spool_id = one.run.lines[0].spool_id if len(one.run.lines) == 1 else None

        return ToConfirmView(
            prints=1,
            attempt_id=one.attempt.attempt_id,
            plate=self._names.plate(one.run.run_id),
            free_after_g=None if spool_id is None else self._free_after(one, spool_id),
            spool=None if spool_id is None else self._names.spool(spool_id),
        )

    def _free_after(self, one: StartedRun, spool_id: UUID) -> Decimal | None:
        """With the slicer's grams. None: it can't be told, because something else is open there."""
        [line] = one.run.lines
        free = self._filament.free[spool_id]
        held_g = self._filament.held_g(one.run.run_id, line)

        if free.net_g is None or held_g is None or line.estimate_g is None:
            return None

        if self._filament.stays_unknown_after(spool_id, one.attempt.attempt_id):
            return None

        left_g = free.net_g - line.estimate_g - (free.reserved_g - held_g)

        return whole_grams_free(max(left_g, Decimal(0)))

    # --- Spools ---

    def _spool(self, spool_id: UUID) -> PlanSpoolView:
        free = self._filament.free[spool_id]
        used_by = self._filament.used_by(spool_id)
        reserved_g = sum(
            (
                one.line.reserved_g
                for listed in self._filament.reservations.values()
                for one in listed
                if one.line.spool_id == spool_id
            ),
            Decimal(0),
        )
        left_g = free.expected_left_g
        # A print of which nobody knows the grams makes what is left unknown too.
        can_tell = left_g is not None and free.free_unknown_until is None and used_by is None

        return PlanSpoolView(
            spool=self._names.spool(spool_id),
            slot=next(
                (
                    line.slot
                    for run in self._now.plan.runs
                    for line in run.lines
                    if line.spool_id == spool_id
                ),
                None,
            ),
            reserved_g=reserved_g,
            free_g=(
                None if free.free_unknown_until is not None else whole_grams_free(free.new_plates_g)
            ),
            free_unknown_until=free.free_unknown_until,
            left_after_g=(
                max(left_g, Decimal(0)).quantize(Decimal(1))
                if can_tell and left_g is not None
                else None
            ),
            is_in_use_by=None if used_by is None else name_of_print(used_by),
            waste_missing=free.reserved_misses_waste,
        )

    def _to_weigh(self) -> FilamentToWeigh | None:
        """A print outside the plan took some, and little stays free."""
        used = {spool_id for one in self._filament.outside_prints() for spool_id in spools_of(one)}
        found = [
            self._names.spool(spool_id)
            for spool_id in self._filament.spool_ids
            if spool_id in used
            and (self._filament.free[spool_id].new_plates_g or Decimal(0)) < LITTLE_LEFT_G
        ]

        return FilamentToWeigh(spools=found) if found else None

    # --- Projects ---

    def _projects(self) -> list[PlanProjectView]:
        found = []
        rows = self._rows.all

        for project_id in dict.fromkeys(row.plate.project_id for row in rows):
            if project_id is None:
                continue

            own = [row for row in rows if row.plate.project_id == project_id]
            coming = [row for row in own if row.place is not None and not row.has_started]
            ends = [row.times.ends_at for row in own if row.place is not None]
            last_ends = [one for one in ends if one is not None]
            found.append(
                PlanProjectView(
                    project_id=project_id,
                    name=self._names.project(project_id),
                    plates_done=sum(row.status is RowStatus.FINISHED for row in own),
                    plates_total=len(own),
                    next_start_at=coming[0].times.starts_at if coming else None,
                    ends_at=max(last_ends) if last_ends and len(last_ends) == len(ends) else None,
                    end_is_tentative=any(row.times.end_is_tentative for row in own),
                    is_first=project_id == self._now.plan.first_project_id,
                )
            )

        return found
