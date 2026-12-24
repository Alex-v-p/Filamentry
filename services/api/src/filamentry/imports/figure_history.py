"""The entries about figures and projects, with their words (docs/design/D9.md)."""

from collections.abc import Sequence
from dataclasses import replace
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    APP,
    NOT_OFFERED,
    ActivityEvent,
    Actor,
    LinkedItem,
    Wording,
)
from filamentry.activity.sentences import change, counted
from filamentry.core.errors import ConflictError
from filamentry.imports import history, history_text, undo_values
from filamentry.imports.history_format import figures as figures_in_words
from filamentry.imports.history_format import sentence_case
from filamentry.imports.models import Estimate, ImportRecord, Plate

# In the facts of an entry: the events of the plates that its undo takes back.
TASK = "figures_task"
_PLATES = "plate_ids"
_IS_TAKEN_BACK = "is_taken_back"


def plate_project(plate_id: UUID) -> str:
    """Which file is the project of the plate."""
    return f"plate.project:{plate_id}"


def record_confirmed(
    session: Session, actor: Actor, confirmed: Sequence[tuple[Plate, Estimate]], task: UUID
) -> None:
    """One entry, also for the 12 plates of one file."""
    first_plate, first_figures = confirmed[0]
    model = history.model_item(session, first_plate.model_id)
    items = [history.plate_item(plate) for plate, _ in confirmed]

    if len(confirmed) == 1:
        detail = f"{sentence_case(figures_in_words(first_figures))}."
        words = history_text.estimate_confirmed(actor, model, items[0], detail)
        sentence, line, own_items = words.sentence, words.detail, words.items
    else:
        # No row in D9 for several plates: the words of one, with the number.
        plates = counted(len(confirmed), "plate")
        names = ", ".join(item.name or "" for item in items)
        line = f"{names}."
        sentence = t"Confirmed the estimates of {plates} of {model}"
        own = replace(model, sentence=t"You confirmed the estimates of {plates}", detail=line)
        own_items = (own,)

    history.log(
        session,
        actor,
        "estimate.confirmed",
        sentence,
        line,
        target=items[0] if len(items) == 1 else model,
        items=[*own_items, *items, *history.estimate_files(session, [one for _, one in confirmed])],
        facts=_facts(task, [plate.id for plate, _ in confirmed]),
        changed_values=[undo_values.plate_estimate(plate.id) for plate, _ in confirmed],
        can_undo=True,
    )


def record_project_chosen(
    session: Session,
    actor: Actor,
    model_id: UUID,
    plates: Sequence[Plate],
    chosen: LinkedItem,
    other: LinkedItem | None,
    task: UUID,
) -> None:
    """The answer to "Which one is your project now?", for all plates that both files have."""
    model = history.model_item(session, model_id)
    detail: Wording | None = None if other is None else t"Was {other}."
    own = replace(model, sentence=t"You chose {chosen} as its project", detail=detail)
    history.log(
        session,
        actor,
        "plate.project_chosen",
        t"Chose {chosen} as the project of {model}",
        detail,
        target=model,
        items=[
            own,
            chosen,
            *([other] if other else []),
            *[history.plate_item(plate) for plate in plates],
        ],
        facts=_facts(task, [plate.id for plate in plates]),
        changed_values=[plate_project(plate.id) for plate in plates],
        can_undo=True,
    )


def record_project_replaced(
    session: Session, model_id: UUID, replaced: Sequence[tuple[Plate, UUID]], new_file_id: UUID
) -> None:
    """No row in D9: a file became the project by its save date, so the app decided it.

    One entry per file. The plates come with the file that was their project before.
    """
    if not replaced:
        return

    model = history.model_item(session, model_id)
    new = file_item(session, new_file_id)
    old = file_item(session, replaced[0][1])
    detail = t"Was {old}."
    own = replace(model, sentence=t"{new} is its project now", detail=detail)
    history.log(
        session,
        APP,
        "plate.project_replaced",
        t"{new} is the project of {model} now",
        detail,
        target=model,
        items=[own, new, old, *[history.plate_item(plate) for plate, _ in replaced]],
        changed_values=[plate_project(plate.id) for plate, _ in replaced],
    )


def record_shape_answer(
    session: Session, actor: Actor, plate: Plate, answer: str, estimate: Estimate, task: UUID
) -> None:
    """No row in D9: the answer to "Is this the shape you sliced?"."""
    model = history.model_item(session, plate.model_id)
    item = history.plate_item(plate)
    detail = f"The shape you sliced: {answer}."
    own = replace(model, sentence=t"You answered about the shape of {item}", detail=detail)
    history.log(
        session,
        actor,
        "estimate.shape_answered",
        t"Answered about the shape of {item} of {model}",
        detail,
        target=item,
        items=[own, item, *history.estimate_files(session, [estimate])],
        facts=_facts(task, [plate.id]),
        changed_values=[undo_values.plate_estimate(plate.id)],
        can_undo=True,
    )


def record_plate_changed(
    session: Session, actor: Actor, plate: Plate, old: str, new: str, task: UUID
) -> None:
    """Copies, colour, material, printer or nozzle, as set in the app."""
    model = history.model_item(session, plate.model_id)
    item = history.plate_item(plate)
    detail = f"{sentence_case(old)} to {new}."
    own = replace(model, sentence=t"You changed what is on {item}", detail=detail)
    history.log(
        session,
        actor,
        "plate.changed",
        t"Changed what is on {item} of {model}",
        detail,
        target=item,
        items=[own, item],
        changes={"plate": change(old, new)},
        facts=_facts(task, [plate.id]),
        changed_values=[undo_values.plate_contents(plate.id)],
        can_undo=True,
    )


def _facts(task: UUID, plate_ids: Sequence[UUID]) -> dict[str, Any]:
    return {TASK: str(task), _PLATES: [str(plate_id) for plate_id in plate_ids]}


# --- Undo -----------------------------------------------------------------------------------------


def undoable(session: Session, event_id: UUID) -> tuple[UUID, list[UUID], bool]:
    """The task and plates of an entry, and whether undoing it puts the task back again."""
    entry = activity.require_undoable(session, event_id)
    task = entry.facts.get(TASK)

    if task is None:
        raise ConflictError(
            "This can't be undone here.",
            code="cannot_be_undone",
            context={"reason": NOT_OFFERED, "by_event_id": None},
        )

    plate_ids = [UUID(one) for one in entry.facts.get(_PLATES, [])]

    if not plate_ids and entry.target_id is not None:
        plate_ids = [entry.target_id]

    return UUID(task), plate_ids, bool(entry.facts.get(_IS_TAKEN_BACK))


def record_undone(session: Session, actor: Actor, event_id: UUID, *, is_put_back: bool) -> UUID:
    entry = activity.get_event(session, event_id)
    text = activity.undo_text(session, event_id)

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="estimate.undone",
            target_type=entry.target_type,
            target_id=entry.target_id,
            target_label=entry.target_label,
            sentence=text.sentence,
            detail=text.detail,
            facts={**entry.facts, _IS_TAKEN_BACK: not is_put_back},
            undoes_event_id=event_id,
        ),
    )


def file_item(session: Session, model_file_id: UUID) -> LinkedItem:
    name = session.scalar(
        select(ImportRecord.file_name)
        .where(ImportRecord.model_file_id == model_file_id)
        .order_by(ImportRecord.id)
        .limit(1)
    )

    return LinkedItem("file", model_file_id, name)
