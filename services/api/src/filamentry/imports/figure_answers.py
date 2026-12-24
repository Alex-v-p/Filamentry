"""What the owner says about the figures and the project of a plate: E4, E5, E11, E12, E20, E21."""

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.core.quantities import format_decimal
from filamentry.imports import figure_history, figure_moves, figure_store
from filamentry.imports.contracts import EstimateState, PlateChange
from filamentry.imports.estimate_state import outcome_key
from filamentry.imports.figure_catch_up import catch_up
from filamentry.imports.figure_events import as_filaments
from filamentry.imports.figure_facts import moment_at
from filamentry.imports.figures.compare import compare
from filamentry.imports.figures.events import (
    FiguresChosen,
    FiguresCompleted,
    FiguresConfirmed,
    PlateChanged,
    ProjectAnswered,
    ShapeAnswered,
)
from filamentry.imports.figures.facts import Line, PlateFacts, ShapeAnswer
from filamentry.imports.figures.fold import apply
from filamentry.imports.figures.plate_state import PlateState
from filamentry.imports.models import Estimate, Plate, PlateStateRow
from filamentry.imports.values import conflicts_from_json, open_conflicts
from filamentry.library import service as library


def _load(session: Session, figure_ids: Collection[UUID]) -> list[tuple[Plate, Estimate]]:
    """The sets with their plates, which are locked in ID order."""
    rows = session.scalars(select(Estimate).where(Estimate.id.in_(figure_ids))).all()

    if not rows or len(rows) != len(set(figure_ids)):
        raise NotFoundError("These figures do not exist.")

    figure_store.lock_plates(session, {row.plate_id for row in rows})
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

    for one in sorted(asked):
        event = ProjectAnswered(new_file, is_new_file)
        figure_store.append(session, actor, one, [event], task)

    catch_up(session, asked)
    new_item = figure_history.file_item(session, new_file_id)
    here_item = figure_history.file_item(session, UUID(here.file.file)) if here else None
    chosen = new_item if is_new_file or here_item is None else here_item
    was = here_item if is_new_file else None
    plates = session.scalars(select(Plate).where(Plate.id.in_(asked)).order_by(Plate.position))
    figure_history.record_project_chosen(session, actor, model_id, plates.all(), chosen, was, task)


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
    figure_store.append(session, actor, plate.id, [ShapeAnswered(str(row.id), answer)], task)
    figure_history.record_shape_answer(session, actor, plate, answer.value, row, task)


# --- The plate ------------------------------------------------------------------------------------


def change_plate(session: Session, actor: Actor, plate_id: UUID, change: PlateChange) -> None:
    """E11. What is changed here lies on top of the project until the whole project comes again."""
    plate = session.get(Plate, plate_id)

    if plate is None or plate.archived_at is not None:
        raise NotFoundError("This plate does not exist.")

    state = catch_up(session, [plate_id])[plate_id]
    event = plate_changed(session, change)
    changed = apply(state, event, 0)

    if not _is_another_plate(changed, state):
        return

    names = _part_names(session, state)
    before = _in_words(state, names)
    after = _in_words(changed, names)

    task = figure_store.new_task()
    figure_store.append(session, actor, plate_id, [event], task)
    plate.updated_at = utc_now()
    figure_history.record_plate_changed(session, actor, plate, before, after, task)


def plate_changed(session: Session, change: PlateChange) -> PlateChanged:
    settings = {}

    if change.printer_model is not None:
        settings["printer"] = change.printer_model.strip().casefold()

    if change.nozzle_mm is not None:
        settings["nozzle"] = f"{change.nozzle_mm.normalize():f}"

    if any(one.copies < 1 for one in change.copies):
        raise InvalidInputError("A plate prints at least one copy of each part.")

    refs = library.revision_refs(session, [one.revision_id for one in change.copies])

    if len(refs) != len({one.revision_id for one in change.copies}):
        raise NotFoundError("One of these part revisions does not exist.")

    return PlateChanged(
        at=moment_at(utc_now(), local_timezone()),
        filaments=as_filaments(change.filaments),
        settings=settings,
        copies={str(refs[one.revision_id].part_id): one.copies for one in change.copies},
    )


def _is_another_plate(changed: PlateState, before: PlateState) -> bool:
    """By the values that the rule compares. The words of the history leave some of them out."""
    if changed.contents != before.contents:
        return True

    found = compare(changed.now().facts, before.now().facts)

    return bool(found.differences or found.missing_on_one_side)


def _part_names(session: Session, state: PlateState) -> dict[str, str]:
    revision_ids = [UUID(one.revision) for one in state.contents if one.revision]
    refs = library.revision_refs(session, revision_ids)

    return {str(ref.part_id): ref.part_name or ref.model_name for ref in refs.values()}


def _copies_in_words(facts: PlateFacts, names: Mapping[str, str]) -> str:
    """``2 copies``, or per part when there are several: ``2 × Frame and 3 × Rail``."""
    copies: Counter[str] = Counter()

    for one in facts.objects or ():
        copies[names.get(one.part or "", "other shape")] += one.copies

    if len(copies) > 1:
        return " and ".join(f"{number} × {name}" for name, number in sorted(copies.items()))

    number = copies.total()

    return f"{number} {'copy' if number == 1 else 'copies'}" if number else ""


def _in_words(state: PlateState, names: Mapping[str, str]) -> str:
    """Copies, filaments, printer and nozzle: what can be changed on the plate itself."""
    facts = state.now().facts
    filaments = [
        " ".join(part for part in (one.colour, one.material) if part)
        for one in facts.filaments or ()
        if one.is_used
    ]
    nozzle = facts.settings.get("nozzle")
    known = [
        _copies_in_words(facts, names),
        " and ".join(one for one in filaments if one),
        facts.settings.get("printer", ""),
        f"{nozzle} mm nozzle" if nozzle else "",
    ]

    return ", ".join(one for one in known if one) or "unknown"


# --- Undo -----------------------------------------------------------------------------------------


def undo_event(session: Session, actor: Actor, event_id: UUID) -> UUID:
    """E20: takes the one act back and works everything out again, so later changes still count.

    Undoing the undo puts it back. Returns the entry about it.
    """
    act = figure_history.undoable(session, event_id)
    catch_up(session, act.plate_ids)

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
