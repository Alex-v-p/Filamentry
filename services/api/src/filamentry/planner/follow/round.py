"""What the app does by itself when something changed, and every minute.

Every step has its own transaction and looks again at what is there, so it can run at any time and
twice changes nothing. The accepted plan never changes here.
"""

from pathlib import PurePath

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from filamentry.alerts import service as alerts
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.ids import new_id
from filamentry.planner import plan_alerts, plan_store, reminders
from filamentry.planner.accepting.finishing import finish_if_done
from filamentry.planner.builds.following import follow_prints
from filamentry.planner.builds.stored import STOPPED
from filamentry.planner.calculating.requests import start_calculation
from filamentry.planner.follow import print_log
from filamentry.planner.follow.facts import OpenPrint, PlanNow, StartedRun, read_plan_now
from filamentry.planner.follow.forecast import forecast_of
from filamentry.planner.follow.panels import needs_second_try
from filamentry.planner.follow.risk import is_noted, next_run
from filamentry.planner.models import RunRow
from filamentry.planner.plan_contracts import CauseCode, FitCheckAnswer, PlanRun, SeenNote
from filamentry.planner.plan_models import FitAnswerRow, SeenNoteRow
from filamentry.planner.problem.added_prints import add_missing_prints
from filamentry.planner.problem.book import BookReader
from filamentry.planner.problem.wishes import current_wishes
from filamentry.planner.schemas_calculate import CalculationRequest
from filamentry.printer import service as printer

# A plan was calculated for this. The key is the print that failed, or the new figures.
_CALCULATED = "calculated_for"


def follow_plan(factory: sessionmaker[Session]) -> None:
    """Projects that are complete, the plan after a failure or a new slice, a plan that is finished,
    reminders and alerts."""
    for step in (
        _link_the_next_plate,
        # Before the plan: whether that is finished depends on the projects.
        follow_prints,
        _finish_plan,
        _calculate_after_failure,
        keep_retries,
        _calculate_after_new_slice,
        _tell_alerts,
        _follow_reminders,
    ):
        with unit_of_work(factory) as session:
            step(session)


# --- Prints ---------------------------------------------------------------------------------------


def _link_the_next_plate(session: Session) -> None:
    """Only an unclaimed printer observation can match the next scheduled file. The printer
    service checks the origin under lock and refuses a manually logged print."""
    now = read_plan_now(session)

    if now is None or not now.is_followed or not now.running:
        return

    run = next_run(now, forecast_of(now))
    plate = None if run is None else now.plates.get(run.plate_id)

    if run is None or plate is None:
        return

    wanted = {
        _plain(plate.name),
        _plain(f"{plate.slicer_plate_id} {plate.name}"),
    }

    for one in now.running:
        if one.print.name is None or _plain(one.print.name) not in wanted:
            continue

        if not _owner_answered(session, one):
            printer.link_by_itself(session, one.attempt_id, run.plate_id, run.run_id)

            return


def _owner_answered(session: Session, one: OpenPrint) -> bool:
    """It has a plate, or the owner took that away or left it out of the plan. Linking it again
    would undo what he said, every minute."""
    if one.print.planned_run_id is not None or one.print.plate_id is not None:
        return True

    if is_noted(session, SeenNote.PRINT_OUTSIDE, str(one.attempt_id)):
        return True

    return print_log.was_ever_linked(session, one.attempt_id)


def _plain(name: str) -> str:
    """The name of a file without its endings, whatever stands between the words."""
    stem = PurePath(name.replace("\\", "/")).name

    for ending in (".gcode.3mf", ".gcode", ".3mf"):
        if stem.lower().endswith(ending):
            stem = stem[: -len(ending)]
            break

    letters = "".join(one if one.isalnum() else " " for one in stem.casefold())

    return " ".join(letters.split())


# --- The plan -------------------------------------------------------------------------------------


def _finish_plan(session: Session) -> None:
    plan_store.lock_planner(session)

    if plan_store.accepted_plan(session) is not None:
        finish_if_done(session, utc_now())


def keep_retries(session: Session) -> None:
    """A real failed copy can be tried again even if there are no hours or no schedule."""
    plan_store.lock_planner(session)
    accepted = plan_store.accepted_plan(session)
    book = BookReader(session, current_wishes(session, accepted)).read()
    retries = [
        PlanRun(
            run_id=run.run_id,
            project_id=run.project_id,
            plate_id=run.plate_id,
            copy_number=run.copy_number,
            try_number=run.try_number,
            is_demo=run.is_demo,
            place=None,
        )
        for run in book.runs.values()
        if run.is_open and not run.is_stored and run.retry_of_id is not None
    ]

    if retries:
        add_missing_prints(session, retries)


def _calculate_after_failure(session: Session) -> None:
    """Once per print, after an owner verdict. The accepted plan stays."""
    plan_store.lock_planner(session)
    now = read_plan_now(session)

    if now is None or not now.is_followed:
        return

    for one in now.started:
        if _waits_for_second_try(now, one) and _is_first_time(session, one.attempt.attempt_id):
            start_calculation(
                session,
                CalculationRequest(
                    cause=CauseCode.PRINT_FAILED,
                    project_id=one.run.project_id,
                    plate_id=one.run.plate_id,
                ),
            )

            return


def _waits_for_second_try(now: PlanNow, one: StartedRun) -> bool:
    """Usage limits stock, never the intention to try again."""
    if not needs_second_try(one):
        return False

    project = None if one.run.project_id is None else now.projects.get(one.run.project_id)

    if project is None or project.state == STOPPED:
        return False

    has_one = select(RunRow.id).where(RunRow.retry_of_id == one.run.run_id).limit(1)

    return now.session.scalar(has_one) is None and not _did_not_fit(now, one)


def _did_not_fit(now: PlanNow, one: StartedRun) -> bool:
    """Then its new version is what the owner plans, with the answers of the fit check."""
    return (
        now.session.scalar(
            select(FitAnswerRow.id)
            .where(
                FitAnswerRow.run_id == one.run.run_id,
                FitAnswerRow.answer == FitCheckAnswer.DOES_NOT_FIT,
            )
            .limit(1)
        )
        is not None
    )


def _calculate_after_new_slice(session: Session) -> None:
    """The repeat of a test got its new slice, and its figures are current."""
    plan_store.lock_planner(session)
    now = read_plan_now(session)

    if now is None or not now.is_followed:
        return

    for run in now.to_print:
        plate = now.plates.get(run.plate_id)
        has_slice = run.is_placeholder and not now.waits_for_slice(run)

        if has_slice and plate is not None and _is_first_time(session, plate.estimate_id):
            start_calculation(
                session,
                CalculationRequest(
                    cause=CauseCode.NEW_FIGURES,
                    project_id=run.project_id,
                    plate_id=run.plate_id,
                ),
            )

            return


def _is_first_time(session: Session, about: object) -> bool:
    """And writes it down, in the transaction that starts the calculation."""
    added = session.scalar(
        insert(SeenNoteRow)
        .values(id=new_id(), note=_CALCULATED, key=str(about), created_at=utc_now())
        .on_conflict_do_nothing()
        .returning(SeenNoteRow.id)
    )

    return added is not None


# --- Telling --------------------------------------------------------------------------------------


def _tell_alerts(session: Session) -> None:
    now = read_plan_now(session)

    if now is None or not now.is_followed:
        return

    if now.needs_new_plan:
        # Its visits are on another clock, so there is none to be in time for.
        alerts.close_other_visits(session, now.source.printer_id, None, now.now)
        return

    plan_alerts.report_plan(session, forecast_of(now))


def _follow_reminders(session: Session) -> None:
    reminders.follow_reminders(session, reminders.weighing_clock(session))
