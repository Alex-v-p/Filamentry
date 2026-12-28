"""Files that move to another revision or go: E14 to E16 of docs/design/D3.md."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any, Self
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.imports import figure_history, figure_store, figure_takeovers, shapes
from filamentry.imports.figure_catch_up import catch_up, plates_with, present_states
from filamentry.imports.figure_events import join_plate
from filamentry.imports.figure_facts import JoiningFile, PartLink
from filamentry.imports.figure_files import joining_again, plates_that_know, record_of
from filamentry.imports.figures.events import FileGone
from filamentry.imports.figures.which_project import Gone
from filamentry.imports.models import ImportRecord, Plate
from filamentry.library import service as library


@dataclass(frozen=True)
class FileMove:
    """What an entry keeps about a file that moved, to take it back or to do it again."""

    file_id: UUID
    # The revisions that it was with, and those that never had it before.
    left: tuple[UUID, ...]
    added: tuple[UUID, ...]
    from_id: UUID
    to_id: UUID

    def as_facts(self) -> dict[str, Any]:
        return {
            "file_id": str(self.file_id),
            "left": [str(one) for one in self.left],
            "added": [str(one) for one in self.added],
            "from_id": str(self.from_id),
            "to_id": str(self.to_id),
        }

    @classmethod
    def from_facts(cls, facts: Mapping[str, Any]) -> Self:
        return cls(
            file_id=UUID(facts["file_id"]),
            left=tuple(UUID(one) for one in facts["left"]),
            added=tuple(UUID(one) for one in facts["added"]),
            from_id=UUID(facts["from_id"]),
            to_id=UUID(facts["to_id"]),
        )


def file_deleted(session: Session, actor: Actor, model_file_id: UUID) -> None:
    """E15: the figures stay with the plate. A project keeps its settings and date there.

    Writes the entry about it, which has no undo (D9). The file itself is up to the module that
    deletes it.
    """
    record = record_of(session, model_file_id)
    plate_ids = plates_that_know(session, model_file_id)
    figure_store.lock_plates(session, plate_ids)
    projects_removed = [
        plate_id
        for plate_id, state in present_states(session, plate_ids).items()
        if (project := state.project) is not None and project.file.file == str(model_file_id)
    ]
    _leave(session, actor, model_file_id, Gone.DELETED)

    if record is not None and record.model_id is not None:
        figure_history.record_file_deleted(
            session, actor, record.model_id, model_file_id, projects_removed=projects_removed
        )


def file_replaced(session: Session, actor: Actor, model_file_id: UUID) -> None:
    """E16: the old content is gone, and the new content joins as a new file (``join_plate``)."""
    _leave(session, actor, model_file_id, Gone.DELETED)


def _leave(
    session: Session, actor: Actor, model_file_id: UUID, how: Gone
) -> tuple[UUID, list[UUID], tuple[UUID, ...]]:
    """The task, the plates that knew the file, and the revisions that it was with."""
    plate_ids = sorted(plates_that_know(session, model_file_id))
    catch_up(session, plate_ids)
    left = shapes.mark_gone(session, model_file_id)
    task = figure_store.new_task()

    for plate_id in plate_ids:
        event = FileGone(str(model_file_id), how)
        figure_store.append(session, actor, plate_id, [event], task)

    return task, plate_ids, tuple(left)


def file_moved(
    session: Session, actor: Actor, model_file_id: UUID, from_id: UUID, to_id: UUID
) -> list[UUID]:
    """E14: the file leaves one revision with its figures, and is a new file at the other one.

    Returns the plates that it joined there. Empty: no single plate prints only that revision, so
    the owner has to say which plate the figures are for. Writes the entry about the move, which
    ``undo_event`` takes back; the caller moves the file itself.
    """
    record = record_of(session, model_file_id)
    candidates = _plates_of_part(session, to_id)
    # All at once and in one order, so that two moves never wait for each other.
    catch_up(session, {*candidates, *plates_that_know(session, model_file_id)})
    task, plate_ids, left = _leave(session, actor, model_file_id, Gone.MOVED)

    if record is None:
        return []

    known_before = shapes.revisions_of_file(session, model_file_id)
    file = _note_at(session, record, model_file_id, from_id, to_id)
    states = catch_up(session, candidates, revision_ids=[to_id], task=task)
    targets = [plate_id for plate_id in candidates if len(states[plate_id].contents) == 1]
    joined = []
    takeovers: tuple[figure_takeovers.Takeover, ...] = ()

    if len(targets) == 1 and len(file.parsed.plates) == 1:
        plate = session.get_one(Plate, targets[0])
        after = join_plate(session, actor, plate, file, file.parsed.plates[0], task, is_moved=True)
        takeovers = figure_takeovers.between(
            {plate.id: states[plate.id].project}, {plate.id: after}
        )
        joined = targets

    added = shapes.revisions_of_file(session, model_file_id).keys() - known_before.keys()
    move = FileMove(model_file_id, left, tuple(sorted(added)), from_id, to_id)
    figure_history.record_file_moved(
        session,
        actor,
        model_file_id,
        (from_id, to_id),
        task,
        sorted({*plate_ids, *candidates}),
        move.as_facts(),
    )

    if record.model_id is not None:
        figure_history.record_projects_replaced(session, record.model_id, takeovers)

    return joined


def _note_at(
    session: Session, record: ImportRecord, model_file_id: UUID, from_id: UUID, to_id: UUID
) -> JoiningFile:
    """The file as it is at the other revision, which gets its shape when it had none."""
    file = _moved_file(session, joining_again(session, record, model_file_id), from_id, to_id)
    shapes.note_file(session, file, comes_back=True)

    return file


def _moved_file(session: Session, file: JoiningFile, from_id: UUID, to_id: UUID) -> JoiningFile:
    refs = library.revision_refs(session, [from_id, to_id])
    target = PartLink(str(refs[to_id].part_id), str(to_id))
    # The objects can still be linked to the revision that the file came with first.
    left_part = str(refs[from_id].part_id) if from_id in refs else None
    links = {
        key: target if link.revision == str(from_id) or link.part == left_part else link
        for key, link in file.links.items()
    }

    # A file without objects was about the one revision that it was filed under.
    if not links:
        links = {entry.key: target for entry in file.parsed.objects}

    return replace(
        file,
        links=links,
        given_to=frozenset({to_id}),
        named_parts={target.revision: target.part},
    )


def _plates_of_part(session: Session, revision_id: UUID) -> list[UUID]:
    """Plates that print this revision, or that can once it is in use."""
    ref = library.revision_refs(session, [revision_id])[revision_id]
    in_use = [
        part.best_revision.revision_id
        for part in library.parts_of(session, ref.model_id)
        if part.part_id == ref.part_id and part.best_revision
    ]

    return sorted(plates_with(session, [revision_id, *in_use]))


# --- Undo -----------------------------------------------------------------------------------------


def restore_shapes(session: Session, move: FileMove) -> None:
    """The file is with the revisions again that it left, and with no other."""
    now = shapes.revisions_of_file(session, move.file_id)
    shapes.set_gone(session, move.file_id, now.keys() - set(move.left), is_gone=True)
    shapes.forget(session, move.file_id, move.added)
    shapes.set_gone(session, move.file_id, move.left, is_gone=False)


def leave_again(session: Session, move: FileMove) -> None:
    """The undo was undone."""
    shapes.mark_gone(session, move.file_id)
    record = record_of(session, move.file_id)

    if record is not None:
        _note_at(session, record, move.file_id, move.from_id, move.to_id)
