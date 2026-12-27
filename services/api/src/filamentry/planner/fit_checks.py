"""Fit checks: what the owner says about test prints, and what that lets go.

The answer belongs to the part, so it goes to the library too. It confirms no print, and no plan
changes by it: a plate that doesn't fit is printed again as a second try in the next proposal.
"""

from collections.abc import Iterable, Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.activity.sentences import change
from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.library import service as library
from filamentry.library.contracts import FitNote, FitResult, RevisionRef
from filamentry.planner import plan_store
from filamentry.planner.builds.links import Links
from filamentry.planner.builds.plate_names import PlateNames
from filamentry.planner.builds.stored import OPEN, find_project, item_of, lock_projects
from filamentry.planner.follow.forecast import forecast
from filamentry.planner.models import ProjectRow, RunRow
from filamentry.planner.plan_contracts import FitCheckAnswer, ForecastRun
from filamentry.planner.plan_models import FitAnswerRow
from filamentry.planner.projects import PROJECT
from filamentry.planner.schemas_builds import (
    FitAnswers,
    FitPartView,
    FitPlateAnswer,
    FitPlateView,
    FitSaved,
    FitView,
)
from filamentry.planner.schemas_plan import TimesView
from filamentry.printer import service as printer
from filamentry.printer.contracts import AttemptState, AttemptSummary

_VERDICTS = {
    FitCheckAnswer.FITS: FitResult.FIT_CONFIRMED,
    FitCheckAnswer.DOES_NOT_FIT: FitResult.POOR_FIT,
}


class ProjectChecks:
    """The fit checks of one project as they are now."""

    def __init__(self, session: Session, project: ProjectRow) -> None:
        self.project = project
        self.links = Links.read(session, project.id)
        self.runs: Sequence[RunRow] = session.scalars(
            select(RunRow)
            .where(RunRow.project_id == project.id)
            .order_by(RunRow.copy_number, RunRow.try_number)
            .execution_options(populate_existing=True)
        ).all()
        self.attempts = {
            one.planned_run_id: one
            for one in printer.attempts_for_runs(session, [run.id for run in self.runs])
        }
        self.answers: dict[UUID, dict[UUID, FitAnswerRow]] = {run.id: {} for run in self.runs}

        for row in session.scalars(
            select(FitAnswerRow)
            .where(FitAnswerRow.project_id == project.id)
            .execution_options(populate_existing=True)
        ):
            self.answers[row.run_id][row.part_id] = row

        # What was on a print is stored with it, and what will be on it stands with its plate.
        names = PlateNames(session, [project])
        self.names = names
        revision_ids = {
            one.revision_id for attempt in self.attempts.values() for one in attempt.contents
        }
        revision_ids |= {
            one.revision_id for plate in names.plates.values() for one in plate.contents
        }
        self.refs = library.revision_refs(session, sorted(revision_ids))

    def tests(self) -> set[UUID]:
        """The plates that others wait for."""
        return {before for before, _ in self.links.waiting}

    def run_to_check(self, plate_id: UUID) -> RunRow | None:
        """The print whose fit is still asked. None: a print of this plate fits.

        As in ``problem.book``: one print that fits is enough, however many copies there are, and
        of the first copy the last try counts.
        """
        runs = [run for run in self.runs if run.plate_id == plate_id]

        if not runs or any(self.fits(run) for run in runs):
            return None

        first = min(run.copy_number for run in runs)

        return [run for run in runs if run.copy_number == first][-1]

    def parts_on(self, run: RunRow) -> list[RevisionRef]:
        attempt = self.attempts.get(run.id)

        if attempt is not None:
            contents = [one.revision_id for one in attempt.contents]
        else:
            plate = self.names.plates.get(run.plate_id)
            contents = [] if plate is None else [one.revision_id for one in plate.contents]

        return [self.refs[one] for one in contents if one in self.refs]

    def fits(self, run: RunRow) -> bool:
        """At least one good piece, and every part with one fits (D5, "Partly good")."""
        attempt = self.attempts.get(run.id)
        answers = {part: FitCheckAnswer(row.answer) for part, row in self.answers[run.id].items()}

        if attempt is None or not answers:
            return False

        failed = {
            self.refs[one.revision_id].part_id
            for one in attempt.contents
            if one.good == 0 and one.revision_id in self.refs
        }
        asked = {ref.part_id for ref in self.parts_on(run)} - failed

        return bool(asked) and all(answers.get(part) is FitCheckAnswer.FITS for part in asked)

    def open_plates(self) -> set[UUID]:
        return {one for one in self.tests() if self.run_to_check(one) is not None}


# --- Reading --------------------------------------------------------------------------------------


def open_checks(session: Session, plate_id: UUID | None) -> FitView:
    """The check that this plate belongs to, else the oldest open one."""
    projects = session.scalars(
        select(ProjectRow)
        .where(ProjectRow.state == OPEN)
        .order_by(ProjectRow.created_at, ProjectRow.id)
    ).all()

    for project in projects:
        checks = ProjectChecks(session, project)
        first = _first_test(checks, plate_id)

        if first is not None:
            return _view(session, checks, _together(checks.links, checks.tests(), first))

    if plate_id is not None:
        raise NotFoundError("This plate has no fit check.")

    return FitView(
        project_id=None,
        project_name=None,
        plates=[],
        waiting=[],
        next_plate=None,
        next_start_at=None,
        new_version_default_at=None,
    )


def _first_test(checks: ProjectChecks, plate_id: UUID | None) -> UUID | None:
    if plate_id is None:
        still_open = checks.open_plates()

        # In the order in which they print.
        return next((run.plate_id for run in checks.runs if run.plate_id in still_open), None)

    if plate_id in checks.tests():
        return plate_id

    return next(iter(sorted(checks.links.checks_before(plate_id))), None)


def _together(links: Links, tests: set[UUID], first: UUID) -> set[UUID]:
    """The tests that the same plates wait for are answered on one page."""
    waiting = links.waiting_for(first)

    return {one for one in tests if links.waiting_for(one) & waiting}


def _view(session: Session, checks: ProjectChecks, tests: set[UUID]) -> FitView:
    project = checks.project
    plan = forecast(session) if _is_planned(session) else None
    times = {} if plan is None else {run.run_id: run for run in plan.runs}
    shown: list[FitPlateView] = []

    for plate_id in tests:
        runs = [run for run in checks.runs if run.plate_id == plate_id]
        run = checks.run_to_check(plate_id) or next((one for one in runs if checks.fits(one)), None)

        if run is not None:
            shown.append(_plate_view(checks, run, times.get(run.id)))

    shown.sort(key=lambda one: (one.times.starts_at is None, one.times.starts_at, one.plate.number))
    waiting_ids = {one for test in tests for one in checks.links.waiting_for(test)}
    waiting = [
        run
        for run in checks.runs
        if run.plate_id in waiting_ids and run.id not in checks.attempts and not run.is_left_out
    ]
    planned = [run for run in waiting if run.id in times]
    following = min(planned, key=lambda run: times[run.id].place) if planned else None
    next_swap = None if plan is None else next((one for one in plan.visits), None)

    return FitView(
        project_id=project.id,
        project_name=checks.names.project_name(project.id),
        plates=shown,
        waiting=[checks.names.view(run, checks.runs) for run in waiting],
        next_plate=None if following is None else checks.names.view(following, checks.runs),
        next_start_at=None if following is None else times[following.id].starts_at,
        new_version_default_at=None if next_swap is None else next_swap.first_action_at,
    )


def _is_planned(session: Session) -> bool:
    return plan_store.accepted_plan(session) is not None


def _plate_view(checks: ProjectChecks, run: RunRow, times: ForecastRun | None) -> FitPlateView:
    attempt = checks.attempts.get(run.id)
    answers = checks.answers[run.id]
    said = next(
        (row for row in answers.values() if row.answer == FitCheckAnswer.DOES_NOT_FIT), None
    )
    # Reason, note and photo go for all chosen parts, so one row says it.
    any_answer = said or next(iter(answers.values()), None)
    good = {} if attempt is None else {one.revision_id: one.good for one in attempt.contents}

    return FitPlateView(
        plate=checks.names.view(run, checks.runs),
        times=_times(attempt, times),
        can_answer=_has_ended(attempt),
        is_confirmed=any(one is not None for one in good.values()),
        parts=[
            FitPartView(
                part_id=ref.part_id,
                revision_id=ref.revision_id,
                name=ref.part_name,
                good_pieces=good.get(ref.revision_id),
                answer=None
                if ref.part_id not in answers
                else FitCheckAnswer(answers[ref.part_id].answer),
            )
            for ref in checks.parts_on(run)
        ],
        reason=None if said is None else said.reason,
        note=None if any_answer is None else any_answer.note,
        photo_id=None if any_answer is None else any_answer.photo_id,
        new_version_at=None if said is None else said.new_version_at,
    )


def _has_ended(attempt: AttemptSummary | None) -> bool:
    return attempt is not None and attempt.state is not AttemptState.RUNNING


def _times(attempt: AttemptSummary | None, planned: ForecastRun | None) -> TimesView:
    """The real times of what printed, else the forecast."""
    if attempt is not None and _has_ended(attempt):
        return TimesView(
            starts_at=attempt.started_at,
            ends_at=attempt.ended_by,
            off_bed_at=None,
            start_is_tentative=False,
            end_is_tentative=False,
        )

    return TimesView(
        starts_at=planned.starts_at if planned else attempt.started_at if attempt else None,
        ends_at=planned.ends_at if planned else None,
        off_bed_at=planned.off_bed_at if planned else None,
        start_is_tentative=bool(planned and planned.starts_tentative),
        end_is_tentative=bool(planned and planned.ends_tentative),
    )


# --- Saving ---------------------------------------------------------------------------------------


def save_answers(session: Session, actor: Actor, answers: FitAnswers) -> FitSaved:
    """The answer also goes to the library, per part. It confirms no print."""
    run_ids = [one.run_id for one in answers.plates]

    if len(set(run_ids)) != len(run_ids):
        raise InvalidInputError("Answer each plate once.")

    plan_store.lock_planner(session)
    runs = {
        run.id: run for run in session.scalars(select(RunRow).where(RunRow.id.in_(run_ids))).all()
    }
    project_ids = {run.project_id for run in runs.values()}

    if len(runs) != len(run_ids) or None in project_ids:
        raise NotFoundError("One of these prints isn't in a project any more.")

    if len(project_ids) != 1:
        raise InvalidInputError("Answer the checks of one project at a time.")

    [project_id] = (one for one in project_ids if one is not None)
    project = lock_projects(session, [project_id])[project_id]
    checks = ProjectChecks(session, project)
    before = _open_waits(checks)
    news: list[FitNote] = []

    for plate in answers.plates:
        news += _save_plate(session, checks, runs[plate.run_id], plate)

    session.flush()
    ends_undo = _tell_library(session, actor, news)
    now = ProjectChecks(session, find_project(session, project_id))
    event_id = _record(session, actor, project, now, answers, ends_undo)
    tests = _all_together(now, {runs[one.run_id].plate_id for one in answers.plates})
    given = [one.answer for plate in answers.plates for one in plate.parts]

    return FitSaved(
        event_id=event_id,
        all_fit=all(now.run_to_check(one) is None for one in tests),
        is_open=any(_is_unanswered(now, one) for one in tests),
        needs_new_plan=FitCheckAnswer.DOES_NOT_FIT in given or _open_waits(now) - before != set(),
    )


def _all_together(checks: ProjectChecks, plate_ids: Iterable[UUID]) -> set[UUID]:
    tests = checks.tests()

    return {
        one
        for plate_id in plate_ids
        for one in (_together(checks.links, tests, plate_id) | {plate_id})
    }


def _open_waits(checks: ProjectChecks) -> set[UUID]:
    """The prints whose fit doesn't let the others go yet."""
    found = [checks.run_to_check(one) for one in checks.tests()]

    return {run.id for run in found if run is not None}


def _is_unanswered(checks: ProjectChecks, plate_id: UUID) -> bool:
    run = checks.run_to_check(plate_id)

    if run is None:
        return False

    said = {row.answer for row in checks.answers[run.id].values()}

    return FitCheckAnswer.DOES_NOT_FIT not in said


def _save_plate(
    session: Session, checks: ProjectChecks, run: RunRow, plate: FitPlateAnswer
) -> list[FitNote]:
    attempt = checks.attempts.get(run.id)

    if attempt is None or not _has_ended(attempt):
        raise ConflictError("This print hasn't ended yet.", code="not_ended")

    on_plate = {ref.part_id: ref for ref in checks.parts_on(run)}
    given = {one.part_id: one.answer for one in plate.parts}

    if len(given) != len(plate.parts):
        raise InvalidInputError("Answer each part once.")

    if not given.keys() <= on_plate.keys():
        raise InvalidInputError("That part wasn't on this plate.")

    misfits = FitCheckAnswer.DOES_NOT_FIT in given.values()

    if misfits and plate.reason is None:
        raise InvalidInputError("Choose what's wrong.", code="choose_a_reason")

    if not misfits and plate.reason is not None:
        raise InvalidInputError("A reason only goes with a part that doesn't fit.")

    news = []

    for part_id, answer in given.items():
        ref = on_plate[part_id]
        row = checks.answers[run.id].get(part_id)
        is_new = row is None or row.answer != answer or row.note != plate.note

        if row is None:
            row = FitAnswerRow(
                project_id=checks.project.id, run_id=run.id, part_id=part_id, answer=answer
            )
            session.add(row)

        fails = answer is FitCheckAnswer.DOES_NOT_FIT
        row.revision_id = ref.revision_id
        row.answer = answer
        row.reason = plate.reason if fails else None
        row.note = plate.note
        row.photo_id = plate.photo_id
        row.new_version_at = plate.new_version_at if fails else None

        # "Not sure" says nothing about the part.
        if is_new and answer in _VERDICTS:
            news.append(_note(ref, answer, plate, attempt.attempt_id))

    return news


def _note(
    ref: RevisionRef, answer: FitCheckAnswer, plate: FitPlateAnswer, attempt_id: UUID
) -> FitNote:
    return FitNote(
        revision_id=ref.revision_id,
        verdict=_VERDICTS[answer],
        note=plate.note,
        noted_on=utc_now().astimezone(local_timezone()).date(),
        attempt_id=attempt_id,
    )


def _tell_library(session: Session, actor: Actor, news: Sequence[FitNote]) -> dict[str, str]:
    """The entry of the project says it, so the library writes none."""
    library.lock_models_of_prints(session, revision_ids=[one.revision_id for one in news])
    ends_undo: dict[str, str] = {}

    for note in news:
        ends_undo |= library.values_changed_by_fit(session, note)
        library.record_fit(session, actor, note, record_event=False)

    return ends_undo


def _record(
    session: Session,
    actor: Actor,
    project: ProjectRow,
    checks: ProjectChecks,
    answers: FitAnswers,
    ends_undo: dict[str, str],
) -> UUID:
    what = item_of(session, project)
    said = {
        str(plate.run_id): {str(one.part_id): one.answer for one in plate.parts}
        for plate in answers.plates
    }
    fitting = sum(
        one.answer is FitCheckAnswer.FITS for plate in answers.plates for one in plate.parts
    )
    total = sum(len(plate.parts) for plate in answers.plates)

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="project.fit_answered",
            target_type=PROJECT,
            target_id=project.id,
            sentence=t"Saved whether the test prints of {what} fit",
            detail=f"{fitting} of {total} parts fit.",
            changes={"open_checks": change(None, len(checks.open_plates()))},
            facts={"answers": said},
            ends_undo=ends_undo,
        ),
    )


# --- For the list of projects ---------------------------------------------------------------------


def waiting_for_owner(session: Session, project: ProjectRow) -> bool:
    """A test print has ended, and nobody said yet whether it fits."""
    checks = ProjectChecks(session, project)

    return any(
        run is not None and _has_ended(checks.attempts.get(run.id)) and _is_unanswered(checks, one)
        for one in checks.tests()
        for run in [checks.run_to_check(one)]
    )
