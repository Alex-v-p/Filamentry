"""The entries about figures and projects, with their words (docs/design/D9.md)."""

from collections.abc import Sequence
from dataclasses import replace
from typing import Any, NamedTuple
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    APP,
    NOT_OFFERED,
    ActivityEntry,
    ActivityEvent,
    Actor,
    LinkedItem,
    Wording,
)
from filamentry.activity.sentences import change
from filamentry.core.errors import ConflictError
from filamentry.imports import figure_store, figure_takeovers, history, history_text, undo_values
from filamentry.imports.figure_takeovers import Takeover
from filamentry.imports.figures.facts import Origin, ShapeAnswer
from filamentry.imports.history_format import figures as figures_in_words
from filamentry.imports.history_format import sentence_case
from filamentry.imports.history_text import SettingChange
from filamentry.imports.models import Estimate, ImportRecord, Plate
from filamentry.library import service as library

# In the facts of an entry: the events of the plates that its undo takes back.
TASK = "figures_task"
_PLATES = "plate_ids"
_IS_TAKEN_BACK = "is_taken_back"
# What the undo needs of a file that moved.
_FILE = "figures_file"
# What it needs of a file that became the project by itself.
_TAKEOVERS = "figures_takeovers"


class Undoable(NamedTuple):
    task: UUID
    plate_ids: list[UUID]
    # Undoing it puts the task back again.
    is_put_back: bool
    file: dict[str, Any] | None
    takeovers: tuple[Takeover, ...]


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
    else:
        words = history_text.estimates_confirmed(actor, model, items)

    history.log(
        session,
        actor,
        "estimate.confirmed",
        words.sentence,
        words.detail,
        target=items[0] if len(items) == 1 else model,
        items=[
            *words.items,
            *items,
            *history.estimate_files(session, [one for _, one in confirmed]),
        ],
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


def record_projects_replaced(
    session: Session, model_id: UUID, takeovers: Sequence[Takeover]
) -> None:
    """A file became the project by itself, usually by its save date. One entry for each file that
    was the project before."""
    by_old_file: dict[UUID, list[Takeover]] = {}

    for one in takeovers:
        by_old_file.setdefault(one.old_file_id, []).append(one)

    for old_file_id, replaced in by_old_file.items():
        _record_project_replaced(session, model_id, old_file_id, replaced)


def _record_project_replaced(
    session: Session, model_id: UUID, old_file_id: UUID, takeovers: Sequence[Takeover]
) -> None:
    new = file_item(session, takeovers[0].new_file_id)
    old = file_item(session, old_file_id)
    plate_ids = [one.plate_id for one in takeovers]
    plates = [session.get_one(Plate, plate_id) for plate_id in plate_ids]
    words = history_text.project_replaced(
        history.model_item(session, model_id), new, old, takeovers[0].saved_later_on
    )
    history.log(
        session,
        APP,
        "plate.project_replaced",
        words.sentence,
        words.detail,
        target=words.items[0],
        items=[*words.items, new, old, *[history.plate_item(plate) for plate in plates]],
        facts={
            **_facts(figure_store.new_task(), plate_ids),
            _TAKEOVERS: figure_takeovers.as_facts(tuple(takeovers)),
        },
        changed_values=[plate_project(plate_id) for plate_id in plate_ids],
        can_undo=True,
    )


def record_shape_answer(
    session: Session,
    actor: Actor,
    plate: Plate,
    answer: ShapeAnswer,
    estimate: Estimate,
    task: UUID,
    *,
    is_old_now: bool,
) -> None:
    item = history.plate_item(plate)
    words = history_text.shape_answered(
        actor,
        history.model_item(session, plate.model_id),
        item,
        answer,
        is_about_slicer=Origin(estimate.origin).is_slicer,
        is_old_now=is_old_now,
    )
    history.log(
        session,
        actor,
        "estimate.shape_answered",
        words.sentence,
        words.detail,
        target=item,
        items=[*words.items, item, *history.estimate_files(session, [estimate])],
        facts=_facts(task, [plate.id]),
        changed_values=[undo_values.plate_estimate(plate.id)],
        can_undo=True,
    )


def record_plate_copies(
    session: Session, actor: Actor, plate: Plate, old: str, new: str, task: UUID
) -> None:
    item = history.plate_item(plate)
    words = history_text.plate_contents_changed(
        actor,
        history.model_item(session, plate.model_id),
        [history_text.PlateChange(item, old, new)],
    )
    history.log(
        session,
        actor,
        "plate.changed",
        words.sentence,
        words.detail,
        target=item,
        items=[*words.items, item],
        changes={"plate": change(old, new)},
        facts=_facts(task, [plate.id]),
        changed_values=[undo_values.plate_contents(plate.id)],
        can_undo=True,
    )


def record_plate_settings(
    session: Session,
    actor: Actor,
    plate: Plate,
    settings: Sequence[SettingChange],
    task: UUID,
    *,
    is_old_now: bool,
) -> None:
    item = history.plate_item(plate)
    words = history_text.plate_settings_changed(
        actor,
        history.model_item(session, plate.model_id),
        item,
        settings,
        is_old_now=is_old_now,
    )
    fields = {one.field for one in settings}

    # Both are stored as one list of filaments, so a later one replaces the other as well.
    if fields & {"colour", "material"}:
        fields |= {"colour", "material"}

    history.log(
        session,
        actor,
        "plate.settings_changed",
        words.sentence,
        words.detail,
        target=item,
        items=[*words.items, item],
        changes={one.field: change(one.old, one.new) for one in settings},
        facts=_facts(task, [plate.id]),
        changed_values=[undo_values.plate_setting(plate.id, one) for one in sorted(fields)],
        can_undo=True,
    )


def record_file_moved(
    session: Session,
    actor: Actor,
    model_file_id: UUID,
    revision_ids: tuple[UUID, UUID],
    task: UUID,
    plate_ids: Sequence[UUID],
    move: dict[str, Any],
) -> None:
    refs = library.revision_refs(session, revision_ids)
    old, new = (refs[one] for one in revision_ids)
    file = file_item(session, model_file_id)
    model = history.model_item(session, new.model_id)
    detail = f"Revision {old.revision_label} to revision {new.revision_label}."
    own = replace(
        model, sentence=t"You moved {file} to revision {new.revision_label}", detail=detail
    )
    revisions = [
        LinkedItem(
            "revision",
            ref.revision_id,
            f"{ref.part_name or ref.model_name}, revision {ref.revision_label}",
        )
        for ref in (old, new)
    ]
    history.log(
        session,
        actor,
        "file.moved_to_revision",
        t"Moved {file} to revision {new.revision_label} of {model}",
        detail,
        target=file,
        items=[own, *revisions],
        changes={"revision": change(str(old.revision_id), str(new.revision_id))},
        facts={**_facts(task, plate_ids), _FILE: move},
        changed_values=[undo_values.file_revision(model_file_id)],
        can_undo=True,
    )


def record_file_deleted(
    session: Session,
    actor: Actor,
    model_id: UUID,
    model_file_id: UUID,
    *,
    projects_removed: Sequence[UUID] = (),
) -> None:
    """Deletion ends undo of an earlier move or choice of this project."""
    file = file_item(session, model_file_id)
    model = history.model_item(session, model_id)
    own = replace(model, sentence=t"You deleted {file}")
    history.log(
        session,
        actor,
        "file.deleted",
        t"Deleted {file} from {model}",
        None,
        target=file,
        items=[own],
        changed_values=[
            undo_values.file_revision(model_file_id),
            *(plate_project(plate_id) for plate_id in projects_removed),
        ],
    )


def _facts(task: UUID, plate_ids: Sequence[UUID]) -> dict[str, Any]:
    return {TASK: str(task), _PLATES: [str(plate_id) for plate_id in plate_ids]}


# --- Undo -----------------------------------------------------------------------------------------


def undoable(session: Session, event_id: UUID) -> Undoable:
    entry = require_undoable(session, event_id)
    task = entry.facts.get(TASK)

    if task is None:
        raise ConflictError(
            "This can't be undone here.",
            code="cannot_be_undone",
            context={"reason": NOT_OFFERED, "by_event_id": None},
        )

    plate_ids = [UUID(one) for one in entry.facts.get(_PLATES, [])]

    if _PLATES not in entry.facts and entry.target_id is not None:
        plate_ids = [entry.target_id]

    return Undoable(
        UUID(task),
        plate_ids,
        bool(entry.facts.get(_IS_TAKEN_BACK)),
        entry.facts.get(_FILE),
        figure_takeovers.from_facts(entry.facts.get(_TAKEOVERS)),
    )


def require_undoable(session: Session, event_id: UUID) -> ActivityEntry:
    """Of several plates that were confirmed together, the refusal names the one in the way."""
    try:
        return activity.require_undoable(session, event_id)
    except ConflictError as refused:
        by_event_id = refused.context.get("by_event_id")

        if refused.code != "cannot_be_undone" or by_event_id is None:
            raise

        plates = _plates_of(session, event_id)
        in_the_way = _plates_of(session, UUID(by_event_id))
        changed = next((plate for plate in plates if plate in in_the_way), None)

        if len(plates) < 2 or changed is None:
            raise

        raise ConflictError(
            f"This can't be undone: {plates[changed]} was changed since.",
            code=refused.code,
            context={
                **refused.context,
                "plate_id": str(changed),
                "plate_name": plates[changed],
            },
        ) from refused


def _plates_of(session: Session, event_id: UUID) -> dict[UUID, str | None]:
    entry = activity.get_event(session, event_id)

    return {item.id: item.name for item in entry.items if item.kind == "plate"}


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
