"""What the owner says about prints and visits. Nothing here reaches a printer."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    ActivityEntry,
    ActivityEvent,
    Actor,
    LinkedItem,
    UndoRule,
)
from filamentry.activity.sentences import change, moment
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.core.ids import new_id
from filamentry.imports.contracts import EstimateState
from filamentry.planner import plan_alerts, plan_store
from filamentry.planner.follow import print_log
from filamentry.planner.follow.facts import PlanNow, read_plan_now
from filamentry.planner.follow.filament import PlanFilament, weighing_key
from filamentry.planner.follow.forecast import calendar_of, forecast_of
from filamentry.planner.follow.missed import late_start
from filamentry.planner.follow.names import Names
from filamentry.planner.follow.risk import is_noted
from filamentry.planner.follow.slots import SlotSteps
from filamentry.planner.follow.spoken_ends import SaidMoment, keep_moment, moments_said
from filamentry.planner.models import RunRow
from filamentry.planner.plan_contracts import (
    MissedVisitAnswer,
    PlanRefusal,
    PlanRun,
    SeenNote,
)
from filamentry.planner.plan_models import SeenNoteRow, VisitAnswerRow
from filamentry.planner.schemas_follow import (
    MarkedView,
    RunningPrintView,
    StartFactsView,
    StartSpool,
    StartSpoolView,
)
from filamentry.printer import service as printer
from filamentry.printer.contracts import SourceKind

# The entries of what the owner said here. The start and the link of a print are entries of the
# print itself.
MARKS = ("attempt.left_outside_plan", "attempt.end_said", "planned_run.kept_out")

# Between two devices the clocks differ a little.
_AHEAD = timedelta(minutes=5)

_WHY_NOT = {
    "already_started": "This plate has a print already.",
    "already_printing": "Another print is going on.",
    "waits_for_slice": "This plate waits for a new slice.",
    "no_estimate": "This plate has no current estimate. Mark it as printed instead.",
}


# --- "Mark as started" ----------------------------------------------------------------------------


def start_facts(session: Session, run_id: UUID) -> StartFactsView:
    now, run = _planned_run(session, run_id)
    names = Names(now)
    why_not = _why_not_started(now, run)
    waits_for = now.fit_check_before(run)

    return StartFactsView(
        plate=names.plate(run_id),
        can_start=why_not is None,
        why_not=why_not,
        busy_with=_running_view(now, names),
        earliest_at=_end_before(now, now.now),
        now=now.now,
        open_fit_check=names.plate_if_planned(waits_for),
        spools=_spools_to_choose(now, run, names),
        duration_s=run.duration_s,
    )


def mark_started(
    session: Session,
    actor: Actor,
    run_id: UUID,
    *,
    started_at: datetime,
    spools: Sequence[StartSpool],
) -> MarkedView:
    """Writes down a print the owner started. Its estimate is held on the spool it really uses, and
    the plate's own reservation stays until the print is confirmed."""
    # Two devices that mark at the same moment must not make two running prints.
    plan_store.lock_planner(session)
    now, run = _planned_run(session, run_id)
    why_not = _why_not_started(now, run)

    if why_not is not None:
        raise ConflictError(_WHY_NOT[why_not], code=why_not)

    _check_start(now, started_at)
    chosen = _checked_spools(now, run, spools)
    is_on_recording = now.source.kind is SourceKind.DEMO and not run.is_demo
    # The print has the real time, and its place in the plan is by the clock of the recording.
    real_start = utc_now() - (now.now - started_at) if is_on_recording else started_at
    attempt_id, event_id = print_log.write_start(
        session,
        actor,
        plate_id=run.plate_id,
        run_id=run_id,
        started_at=real_start.astimezone(UTC),
        spools=chosen,
    )

    if is_on_recording:
        keep_moment(session, SaidMoment.STARTED, attempt_id, started_at)

    return MarkedView(attempt_id=attempt_id, event_id=event_id)


def _planned_run(session: Session, run_id: UUID) -> tuple[PlanNow, PlanRun]:
    now = read_plan_now(session)

    if now is None:
        raise ConflictError("There is no accepted plan.", code=PlanRefusal.NO_ACCEPTED_PLAN)

    run = next((one for one in now.plan.runs if one.run_id == run_id), None)

    if run is None or run_id not in now.rows:
        raise NotFoundError("This plate isn't in your plan.")

    return now, run


def _why_not_started(now: PlanNow, run: PlanRun) -> str | None:
    """A code of ``_WHY_NOT``. An open fit check is only a warning."""
    if run.run_id in now.attempts:
        return "already_started"

    if now.running:
        return "already_printing"

    if now.waits_for_slice(run):
        return "waits_for_slice"

    # A plate of the plan keeps its place and grams when its figures stop being current.
    if run.place is not None:
        return None

    plate = now.plates.get(run.plate_id)
    is_current = (
        plate is not None and plate.state is not None and plate.state.state is EstimateState.CURRENT
    )

    return None if is_current else "no_estimate"


def _check_start(now: PlanNow, started_at: datetime) -> None:
    if started_at > now.now + _AHEAD:
        raise InvalidInputError("Enter a time that has passed.", code="in_the_future")

    before = _end_before(now, now.now)

    if before is not None and started_at < before:
        raise InvalidInputError(
            "The print before it hadn't ended yet.",
            code="before_last_print_ended",
            context={"ends_at": before.isoformat()},
        )


def _end_before(now: PlanNow, moment_now: datetime) -> datetime | None:
    """The end of the last print, as far as the app knows of one."""
    ends = [
        *(one.ends_at for one in now.started if one.has_ended and one.ends_at is not None),
        *(one.ends_at for one in now.open_prints if one.has_ended and one.ends_at is not None),
    ]
    last = max(ends, default=None)

    return None if last is None else min(last, moment_now)


def _checked_spools(now: PlanNow, run: PlanRun, spools: Sequence[StartSpool]) -> dict[int, UUID]:
    """One spool per colour, of the material and colour of the plate."""
    chosen = {one.channel: one.spool_id for one in spools}
    offered = {(one.channel, one.spool.spool_id) for one in _spools_to_choose(now, run, Names(now))}
    channels = {channel for channel, _ in offered} | {line.channel for line in run.lines}

    if len(chosen) != len(spools) or set(chosen) != channels:
        raise InvalidInputError("Choose one spool for every colour.", code="spool_per_colour")

    for channel, spool_id in chosen.items():
        if (channel, spool_id) not in offered:
            raise InvalidInputError(
                "Choose a spool of this material and colour.",
                code="other_filament",
                context={"channel": channel},
            )

    return chosen


def _spools_to_choose(now: PlanNow, run: PlanRun, names: Names) -> list[StartSpoolView]:
    """Per colour the planned one first, then those in the printer."""
    filament = PlanFilament(now)
    slots = SlotSteps(now, [])
    planned = {line.channel: line for line in run.lines}
    plate = now.plates.get(run.plate_id)
    channels = {one.channel: one for one in (() if plate is None else plate.channels)}
    found: list[StartSpoolView] = []

    for channel in sorted({*channels, *planned}):
        line = planned.get(channel)
        planned_id = None if line is None else line.spool_id
        spool_ids = [] if planned_id is None else [planned_id]

        if channel in channels:
            alike = [
                stock.spool_id
                for stock in filament.alike(run, channels[channel])
                if stock.spool_id != planned_id
            ]
            spool_ids += sorted(
                alike,
                key=lambda one: (slots.slot_of(one) is None, names.stock(one).label, one),
            )

        found += [
            StartSpoolView(
                channel=channel,
                spool=names.spool(spool_id),
                is_planned=spool_id == planned_id,
                slot=slots.slot_of(spool_id),
            )
            for spool_id in spool_ids
        ]

    return found


def _running_view(now: PlanNow, names: Names) -> RunningPrintView | None:
    if not now.running:
        return None

    one = now.running[-1]

    return RunningPrintView(
        attempt_id=one.attempt_id,
        plate=names.plate_if_planned(one.print.planned_run_id),
        name=one.print.name,
        started_at=one.started_at,
        ends_at=one.ends_at,
        end_known_from=one.end_known_from,
        progress_pct=one.progress_pct,
    )


# --- A print outside the plan ---------------------------------------------------------------------


def link_print(session: Session, actor: Actor, attempt_id: UUID, run_id: UUID) -> UUID:
    """ "It's one of my plates". Returns the entry in the history, for Undo."""
    plan_store.lock_planner(session)
    now, run = _planned_run(session, run_id)

    if run_id in now.attempts:
        raise ConflictError(_WHY_NOT["already_started"], code="already_started")

    return print_log.link(session, actor, attempt_id, plate_id=run.plate_id, run_id=run_id)


def leave_outside(session: Session, actor: Actor, attempt_id: UUID) -> UUID | None:
    """ "Leave it out of the plan". None: that was said already."""
    called, items = print_log.called(session, attempt_id)

    if not _note(session, SeenNote.PRINT_OUTSIDE, str(attempt_id)):
        return None

    name = _value_name("print_outside", attempt_id)

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="attempt.left_outside_plan",
            target_type="attempt",
            target_id=attempt_id,
            sentence=t"Left {called} out of the plan",
            items=items,
            undo=UndoRule(possible=True, depends_on=(name,)),
            ends_undo={name: CHANGED_SINCE},
        ),
    )


def say_when_it_ends(
    session: Session, actor: Actor, attempt_id: UUID, ends_at: datetime | None
) -> UUID | None:
    # Two devices can say it at the same moment, and only one end can be kept.
    plan_store.lock_planner(session)
    called, items = print_log.called(session, attempt_id)
    answer = printer.print_answers(session, [attempt_id]).get(attempt_id)

    if answer is None or not answer.is_running:
        raise ConflictError("This print has ended.", code="not_running")

    if ends_at is not None and ends_at <= printer.source_state(session).now:
        raise InvalidInputError("Enter a time that is still to come.", code="in_the_past")

    before = moments_said(session, SaidMoment.ENDS, [attempt_id]).get(attempt_id)

    if before == ends_at:
        return None

    keep_moment(session, SaidMoment.ENDS, attempt_id, ends_at)
    name = _value_name("print_ends", attempt_id)
    in_words = ["Unknown" if one is None else moment(one) for one in (before, ends_at)]

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="attempt.end_said",
            target_type="attempt",
            target_id=attempt_id,
            sentence=t"Changed the end of {called}",
            detail=" to ".join(in_words),
            changes={"ends_at": change(_stored(before), _stored(ends_at))},
            items=items,
            undo=UndoRule(possible=True, depends_on=(name,)),
            ends_undo={name: CHANGED_SINCE},
        ),
    )


# --- Visits, plates left out and risk -------------------------------------------------------------


def answer_missed_visit(
    session: Session, actor: Actor, run_id: UUID, planned_at: datetime, answer: MissedVisitAnswer
) -> None:
    """Once per plate and visit, the same on every device."""
    now, _ = _planned_run(session, run_id)
    late = late_start(now, forecast_of(now), calendar_of(now))

    if late is None or late.run.run_id != run_id or late.planned_at != planned_at:
        raise ConflictError("The plan moved on since.", code="another_visit")

    session.execute(
        insert(VisitAnswerRow)
        .values(
            id=new_id(),
            plan_id=now.plan.plan_id,
            run_id=run_id,
            planned_at=planned_at,
            answer=answer,
        )
        .on_conflict_do_update(
            index_elements=["plan_id", "run_id", "planned_at"], set_={"answer": answer}
        )
    )


def keep_out(session: Session, actor: Actor, run_id: UUID) -> UUID | None:
    """ "Keep it left out": left out by the owner from now on. It isn't part of the draft."""
    plan_store.lock_planner(session)
    now, run = _planned_run(session, run_id)

    if run.place is not None:
        raise ConflictError("This plate is in your plan.", code="in_your_plan")

    row = session.get_one(RunRow, run_id, with_for_update=True, populate_existing=True)

    if row.is_left_out:
        return None

    row.is_left_out = True
    _note(session, SeenNote.ROOM_IN_PLAN, str(run.plate_id))
    plan_alerts.room_is_kept_out(session, run.plate_id, now.now)
    names = Names(now)
    plate = LinkedItem("plate", run.plate_id, names.name(run_id))
    project = names.project(run.project_id)
    name = _value_name("left_out", run_id)

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="planned_run.kept_out",
            target_type="planned_run",
            target_id=run_id,
            target_label=plate.name,
            sentence=t"Left out {plate}" if project is None else t"Left out {plate} of {project}",
            facts={"plate_id": str(run.plate_id)},
            undo=UndoRule(possible=True, depends_on=(name,)),
            ends_undo={name: CHANGED_SINCE},
        ),
    )


def keep_risk(session: Session, actor: Actor, run_id: UUID) -> UUID | None:
    """ "Keep the plan", although no spool can hold a second try. It has no undo, and D9 has no
    entry for it: the note itself is what the earlier versions show."""
    _planned_run(session, run_id)
    _note(session, SeenNote.RETRY_RISK, str(run_id))

    return None


def keep_short_spool(
    session: Session, actor: Actor, spool_id: UUID, weighed_at: datetime | None
) -> UUID | None:
    """ "Keep my plan", although this spool is short since that weighing. As ``keep_risk``: the row
    of the plate goes on saying it, and the next weighing asks again."""
    now = read_plan_now(session)

    if now is None:
        raise ConflictError("There is no accepted plan.", code=PlanRefusal.NO_ACCEPTED_PLAN)

    key = weighing_key(spool_id, weighed_at)

    # Said already, also when the shortage was solved since.
    if is_noted(session, SeenNote.SHORT_AFTER_WEIGHING, key):
        return None

    is_short = any(one.spool_id == spool_id for one in PlanFilament(now).shortages())

    if not is_short or weighing_key(spool_id, Names(now).stock(spool_id).measured_at) != key:
        raise ConflictError("The plan moved on since.", code="another_weighing")

    _note(session, SeenNote.SHORT_AFTER_WEIGHING, key)

    return None


# --- Undo -----------------------------------------------------------------------------------------


def is_mark(action: str) -> bool:
    """Whether ``undo_mark`` can undo an entry of this kind, besides those of a print."""
    return action in MARKS


def undo_mark(session: Session, actor: Actor, event_id: UUID) -> UUID | None:
    """Takes back one of the marks above by its entry, and returns the entry of that. Undoing an
    undo puts it back. None: it is not an entry of a mark. ``planner.undoing`` calls it for entries
    it doesn't know."""
    plan_store.lock_planner(session)
    root = activity.get_event(session, event_id)
    is_undo = True

    while root.undoes_event_id is not None:
        root = activity.get_event(session, root.undoes_event_id)
        is_undo = not is_undo

    if not is_mark(root.action):
        return event_id if print_log.undo_act(session, actor, event_id) else None

    activity.require_undoable(session, event_id)
    assert root.target_id is not None  # noqa: S101 - each of them names its print
    _set_mark(session, root, root.target_id, is_undo=is_undo)
    words = activity.undo_text(session, event_id)

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=f"{root.action}_{'undone' if is_undo else 'put_back'}",
            target_type=root.target_type,
            target_id=root.target_id,
            sentence=words.sentence,
            detail=words.detail,
            undoes_event_id=event_id,
        ),
    )


def _set_mark(session: Session, root: ActivityEntry, target_id: UUID, *, is_undo: bool) -> None:
    match root.action:
        case "attempt.left_outside_plan":
            _set_note(session, SeenNote.PRINT_OUTSIDE, str(target_id), is_there=not is_undo)
        case "attempt.end_said":
            stored = root.changes["ends_at"]["from" if is_undo else "to"]
            said = None if stored is None else datetime.fromisoformat(stored)
            keep_moment(session, SaidMoment.ENDS, target_id, said)
        case "planned_run.kept_out":
            row = session.get(RunRow, target_id, with_for_update=True, populate_existing=True)

            if row is not None:
                row.is_left_out = not is_undo

            plate_id = root.facts["plate_id"]
            _set_note(session, SeenNote.ROOM_IN_PLAN, plate_id, is_there=not is_undo)


# --- Notes ----------------------------------------------------------------------------------------


def _note(session: Session, note: SeenNote, key: str) -> bool:
    """False: it was there already, also when another device just wrote it."""
    if is_noted(session, note, key):
        return False

    added = session.scalar(
        insert(SeenNoteRow)
        .values(id=new_id(), note=note, key=key, created_at=utc_now())
        .on_conflict_do_nothing()
        .returning(SeenNoteRow.id)
    )

    return added is not None


def _set_note(session: Session, note: SeenNote, key: str, *, is_there: bool) -> None:
    if is_there:
        _note(session, note, key)
    else:
        _forget(session, note, key)


def _forget(session: Session, note: SeenNote, key: str) -> None:
    for row in session.scalars(
        select(SeenNoteRow).where(SeenNoteRow.note == note, SeenNoteRow.key == key)
    ):
        session.delete(row)

    session.flush()


def _value_name(kind: str, target_id: UUID) -> str:
    return f"planner.{kind}:{target_id}"


def _stored(at: datetime | None) -> str | None:
    return None if at is None else at.isoformat()
