"""What the owner says about the figures and the project of a plate: E4, E12, E20 and E21."""

from collections.abc import Collection, Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.core.quantities import format_decimal
from filamentry.imports import figure_history, figure_moves, figure_store, figure_takeovers
from filamentry.imports.contracts import EstimateState
from filamentry.imports.estimate_state import outcome_key
from filamentry.imports.figure_catch_up import catch_up
from filamentry.imports.figures.events import (
    FiguresChosen,
    FiguresCompleted,
    FiguresConfirmed,
    ProjectAnswered,
    ProjectKept,
    ShapeAnswered,
)
from filamentry.imports.figures.facts import Line, ShapeAnswer
from filamentry.imports.figures.plate_state import ProjectHere
from filamentry.imports.figures.state import State
from filamentry.imports.figures.which_project import ProjectReason
from filamentry.imports.models import Estimate, Plate, PlateStateRow
from filamentry.imports.values import conflicts_from_json, open_conflicts


def _load(session: Session, figure_ids: Collection[UUID]) -> list[tuple[Plate, Estimate]]:
    """The sets with their plates, which are locked in ID order."""
    rows = session.scalars(select(Estimate).where(Estimate.id.in_(figure_ids))).all()

    if not rows or len(rows) != len(set(figure_ids)):
        raise NotFoundError("These figures do not exist.")

    figure_store.lock_plates(session, {row.plate_id for row in rows})
    # The undo of the file that brought them can have been first.
    rows = session.scalars(
        select(Estimate)
        .where(Estimate.id.in_(figure_ids))
        .execution_options(populate_existing=True)
    ).all()

    if len(rows) != len(set(figure_ids)):
        raise ConflictError("These figures are no longer with their plate.", code="figures_gone")

    plates = {
        plate.id: plate
        for plate in session.scalars(
            select(Plate).where(Plate.id.in_([row.plate_id for row in rows]))
        )
    }

    if any(row.place is None or plates[row.plate_id].archived_at is not None for row in rows):
        raise ConflictError("These figures are no longer with their plate.", code="figures_gone")

    pairs = [(plates[row.plate_id], row) for row in rows]

    return sorted(pairs, key=lambda pair: (pair[0].model_id, pair[0].position, pair[0].id))


# --- The tick -------------------------------------------------------------------------------------


def confirm_figures(
    session: Session, actor: Actor, figure_ids: Sequence[UUID], shown_key: str
) -> None:
    """ "I sliced the plate as it is now", for one or for several plates of one file.

    Works everything out again first. Another outcome than the page showed stores nothing.
    """
    pairs = _load(session, figure_ids)
    states = catch_up(session, [plate.id for plate, _ in pairs])
    to_confirm = []

    for plate, row in pairs:
        verdict = states[plate.id].verdict(str(row.id))

        if not verdict.shape_not_checked:
            raise ConflictError(
                "These figures hold the shape, so there is nothing to confirm.",
                code="nothing_to_confirm",
            )

        # A repeat changes nothing, whatever the page showed.
        if verdict.state.value != EstimateState.CURRENT:
            to_confirm.append((plate, row))

    if not to_confirm:
        return

    keys = {outcome_key(states[plate.id], str(row.id)) for plate, row in pairs}

    if keys != set(shown_key.split(".")):
        raise ConflictError(
            "This changed while you were looking. Look at it again.", code="outcome_changed"
        )

    for plate, row in to_confirm:
        state = states[plate.id].verdict(str(row.id)).state.value

        if state != EstimateState.NOT_CONFIRMED:
            raise ConflictError(
                "These figures can't be confirmed. Slice the plate again or enter new figures.",
                code="cannot_be_confirmed",
                context={"state": state},
            )

    task = figure_store.new_task()

    for plate, row in to_confirm:
        event = FiguresConfirmed(str(row.id))
        figure_store.append(session, actor, plate.id, [event], task)

    figure_history.record_confirmed(session, actor, to_confirm, task)


# --- Which figures --------------------------------------------------------------------------------


def choose(session: Session, actor: Actor, plate: Plate, estimate: Estimate, task: UUID) -> bool:
    """Puts current figures in use. False: they were in use already, so nothing changed."""
    set_id = str(estimate.id)
    state = catch_up(session, [plate.id])[plate.id]

    if set_id not in state.sets:
        raise ConflictError("These figures are no longer with their plate.", code="figures_gone")

    in_use = state.in_use(state.sets[set_id].figures.for_filaments)
    is_in_use = in_use is not None and in_use.figures.id == set_id
    is_asked = any(set_id in (one.there, one.new) for one in state.choices)

    if not is_in_use and state.verdict(set_id).state.value != EstimateState.CURRENT:
        raise ConflictError(
            "Only figures that are current can be used.",
            code="not_current",
            context={"state": state.verdict(set_id).state.value},
        )

    if not is_in_use or is_asked:
        figure_store.append(session, actor, plate.id, [FiguresChosen(set_id)], task)

    return not is_in_use


def choose_value(
    session: Session, actor: Actor, estimate_id: UUID, kind: str, chosen_origin: str
) -> None:
    """One of two totals or times that the file gives. It stays a figure of the slicer."""
    [(plate, row)] = _load(session, [estimate_id])
    state = catch_up(session, [plate.id])[plate.id]
    conflicts = conflicts_from_json(row.conflicts)
    asked = next((one for one in conflicts if one.kind == kind), None)

    if asked is None:
        return

    value = next((one for one in asked.values if one.origin == chosen_origin), None)

    if value is None:
        raise InvalidInputError("Choose one of the two values in the file.")

    if kind == "plate_total" and len(row.channels) > 1:
        raise ConflictError("Enter the grams of each colour.", code="split_needed")

    lines = state.sets[str(row.id)].figures.lines

    if kind == "plate_total":
        row.total_grams = value.amount
        row.channels = [{**data, "grams": format_decimal(value.amount)} for data in row.channels]
        lines = tuple(
            Line(one.channel, value.amount, one.material, one.colour, one.not_used) for one in lines
        )
    else:
        row.duration_s = int(value.amount)

    row.conflicts = [data for data in row.conflicts if data["kind"] != kind]
    event = FiguresCompleted(
        str(row.id),
        lines,
        row.total_grams,
        row.duration_s,
        **open_conflicts(row),
    )
    figure_store.append(session, actor, plate.id, [event], figure_store.new_task())


# --- The project ----------------------------------------------------------------------------------


def answer_project(
    session: Session, actor: Actor, plate_id: UUID, new_file_id: UUID, *, is_new_file: bool
) -> None:
    """ "Which one is your project now?", for every plate on which it is asked about that file."""
    model_id = session.scalar(select(Plate.model_id).where(Plate.id == plate_id))

    if model_id is None:
        raise NotFoundError("This plate does not exist.")

    plate_ids = session.scalars(
        select(Plate.id)
        .join(PlateStateRow, PlateStateRow.plate_id == Plate.id)
        .where(Plate.model_id == model_id, PlateStateRow.has_open_question)
    ).all()
    states = catch_up(session, plate_ids)
    new_file = str(new_file_id)
    asked = [one for one in plate_ids if any(q.new.file == new_file for q in states[one].questions)]

    # A repeat, or a question that a later file decided.
    if not asked:
        return

    task = figure_store.new_task()
    here = states[asked[0]].project
    answered = {
        one: figure_store.append(
            session, actor, one, [ProjectAnswered(new_file, is_new_file)], task
        )
        for one in sorted(asked)
    }

    catch_up(session, asked)
    new_item = figure_history.file_item(session, new_file_id)
    here_item = figure_history.file_item(session, UUID(here.file.file)) if here else None
    chosen = new_item if is_new_file or here_item is None else here_item
    was = here_item if is_new_file else None
    plates = session.scalars(select(Plate).where(Plate.id.in_(asked)).order_by(Plate.position))
    figure_history.record_project_chosen(session, actor, model_id, plates.all(), chosen, was, task)

    # The other open questions are asked again against the chosen file, and a date can decide them.
    chosen_projects = {
        one: ProjectHere(question.combination, question.new, ProjectReason.ANSWER)
        for one in asked
        for question in states[one].questions
        if is_new_file and question.new.file == new_file
    }
    takeovers = figure_takeovers.between(chosen_projects, answered)
    figure_history.record_projects_replaced(session, model_id, takeovers)


def answer_shape(session: Session, actor: Actor, estimate_id: UUID, answer: ShapeAnswer) -> None:
    """ "Is this the shape you sliced?" for one set of figures."""
    [(plate, row)] = _load(session, [estimate_id])
    state = catch_up(session, [plate.id])[plate.id]
    facts = state.plate_for(state.sets[str(row.id)]).facts

    if not any(one.shape or one.unread_in for one in facts.objects or ()):
        raise ConflictError("This plate has no shape yet.", code="no_shape")

    known = state.sets[str(row.id)].figures.shape_answers

    if known and all(
        known.get(one.shape or one.revision or "") is answer for one in facts.objects or ()
    ):
        return

    task = figure_store.new_task()
    event = ShapeAnswered(str(row.id), answer)
    after = figure_store.append(session, actor, plate.id, [event], task)
    # Until the answer the shape was only open, also for figures that couldn't be compared by it.
    is_old_now = after.state_in_use is State.OLD and state.state_in_use not in (None, State.OLD)
    figure_history.record_shape_answer(
        session, actor, plate, answer, row, task, is_old_now=is_old_now
    )


# --- Undo -----------------------------------------------------------------------------------------


def undo_event(session: Session, actor: Actor, event_id: UUID) -> UUID:
    """E20: takes the one act back and works everything out again, so later changes still count.

    Undoing the undo puts it back. Returns the entry about it.
    """
    act = figure_history.undoable(session, event_id)
    figure_store.lock_plates(session, act.plate_ids)
    # A newer edit could have been committed while we waited for the plates.
    figure_history.require_undoable(session, event_id)
    catch_up(session, act.plate_ids)

    if act.takeovers:
        _undo_takeovers(session, actor, act)
        catch_up(session, act.plate_ids)

        return figure_history.record_undone(session, actor, event_id, is_put_back=act.is_put_back)

    for plate_id in sorted(act.plate_ids):
        if act.is_put_back:
            figure_store.put_back(session, plate_id, act.task)
        else:
            figure_store.take_back(session, plate_id, act.task)

    if act.file is not None:
        move = figure_moves.FileMove.from_facts(act.file)
        change_shapes = figure_moves.leave_again if act.is_put_back else figure_moves.restore_shapes
        change_shapes(session, move)

    catch_up(session, act.plate_ids)

    return figure_history.record_undone(session, actor, event_id, is_put_back=act.is_put_back)


def _undo_takeovers(session: Session, actor: Actor, act: figure_history.Undoable) -> None:
    """The file from before is the project again, and the later one is one that lost.

    The later file did more than become the project, so nothing of it is taken back. This undo is an
    event of its own, which goes when the undo is undone.
    """
    for one in sorted(act.takeovers, key=lambda one: one.plate_id):
        if act.is_put_back:
            figure_store.take_back(session, one.plate_id, act.task)
        else:
            event = ProjectKept(str(one.old_file_id), str(one.new_file_id))
            figure_store.keep_project(session, actor, one.plate_id, event, act.task)
