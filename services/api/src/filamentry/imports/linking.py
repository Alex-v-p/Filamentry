"""Linking the objects of a file to part revisions, automatically or as the owner says."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.core.errors import InvalidInputError
from filamentry.imports import parts, plates, slice_contents
from filamentry.imports.grouping import ObjectGroup, PartChange, name_key
from filamentry.imports.models import ProjectObject, SlicerProject
from filamentry.imports.objects import object_rows, refresh_plate
from filamentry.imports.parts import add_first_revision, revision_for_part
from filamentry.library import service as library
from filamentry.library.contracts import NewPart, PartInfo, PartKind, RevisionRef


@dataclass(frozen=True)
class LinkRules:
    """What is already decided about where a file's objects go."""

    revision_id: UUID | None = None  # the file was added to this revision: everything is it
    new_revisions: Mapping[UUID, UUID] = field(default_factory=dict)  # part -> changed revision
    fallback_revision_id: UUID | None = None  # for objects that match no part
    # The owner saw that shapes changed. It says nothing about which objects are one part.
    accept_changed: bool = False
    is_new_model: bool = False  # made for this file, so the file says how many copies it needs
    # Files grouped into one model: a shape the model does not have yet is asked about.
    ask_unmatched: bool = False


@dataclass(frozen=True)
class Links:
    revision_of_key: dict[str, UUID]
    complete: bool  # False: the owner has to say which parts the rest are


def link_groups(
    session: Session,
    actor: Actor,
    model_id: UUID,
    groups: Sequence[ObjectGroup],
    rules: LinkRules,
    project_revision_id: UUID | None = None,
) -> Links:
    """Links what is certain enough. A simple file needs no question at all."""
    model_parts = {part.part_id: part for part in library.parts_of(session, model_id)}
    every_key = [key for group in groups for key in group.object_keys]

    if rules.revision_id is not None:
        return Links(dict.fromkeys(every_key, rules.revision_id), complete=True)

    has_other_piece = (
        rules.ask_unmatched
        and any(g.existing_part_id is None or g.change is not PartChange.SAME for g in groups)
        and bool(parts.linked_objects(session, model_id))
    )
    # An unsure grouping, such as one shape under two names, is never applied by itself.
    is_unsure = any(
        group.may_be_several_parts
        or (group.change is PartChange.CHANGED_SHAPE and not rules.accept_changed)
        for group in groups
    )
    nothing_to_choose = (
        len(model_parts) == 1 and len(groups) <= 1 and not has_other_piece and not is_unsure
    )
    in_project = (
        library.revision_refs(session, [project_revision_id]).get(project_revision_id)
        if project_revision_id
        else None
    )

    if nothing_to_choose and not rules.new_revisions and rules.fallback_revision_id is None:
        part = next(iter(model_parts.values()))
        recorded = groups[0].existing_revision_id if groups else None

        if recorded is None and in_project and in_project.part_id == part.part_id:
            recorded = in_project.revision_id

        only = recorded or revision_for_part(session, actor, part)

        if rules.is_new_model and groups and groups[0].copies > 1:
            library.update_part(session, actor, part.part_id, quantity=groups[0].copies)

        return Links(dict.fromkeys(every_key, only), complete=True)

    revision_of_key: dict[str, UUID] = {}
    complete = True

    for group in groups:
        revision_id = _revision_of_group(session, actor, group, model_parts, rules, in_project)

        if revision_id is None:
            complete = False
        else:
            revision_of_key.update(dict.fromkeys(group.object_keys, revision_id))

    return Links(revision_of_key, complete)


def _revision_of_group(
    session: Session,
    actor: Actor,
    group: ObjectGroup,
    model_parts: dict[UUID, PartInfo],
    rules: LinkRules,
    in_project: RevisionRef | None,
) -> UUID | None:
    # No earlier answer covers this: a new name for a known shape may be another part.
    if group.may_be_several_parts:
        return None

    part = model_parts.get(group.existing_part_id) if group.existing_part_id else None

    if part is not None:
        if part.part_id in rules.new_revisions:
            return rules.new_revisions[part.part_id]

        if group.change is PartChange.SAME or rules.accept_changed:
            if group.existing_revision_id:
                return group.existing_revision_id

            if in_project and in_project.part_id == part.part_id:
                return in_project.revision_id

            return revision_for_part(session, actor, part)

    return rules.fallback_revision_id


def suggest_answered_part(
    session: Session, groups: Sequence[ObjectGroup], rules: LinkRules, links: Links
) -> list[ObjectGroup]:
    """Proposes the part the owner just named for the one group that is still open."""
    still_open = [
        group
        for group in groups
        if group.change is not PartChange.SAME
        and not links.revision_of_key.keys() & set(group.object_keys)
    ]

    if rules.fallback_revision_id is None or len(still_open) != 1:
        return list(groups)

    refs = library.revision_refs(session, [rules.fallback_revision_id])
    part_id = refs[rules.fallback_revision_id].part_id

    return [
        replace(group, existing_part_id=part_id, change=PartChange.SAME)
        if group is still_open[0]
        else group
        for group in groups
    ]


@dataclass(frozen=True)
class PartChoice:
    """One part as the owner confirmed it."""

    name: str
    # None leaves an existing part as it is; a new part then gets the usual one, needed copy.
    quantity: int | None
    kind: PartKind | None
    object_keys: tuple[str, ...]
    existing_part_id: UUID | None = None


def apply_choices(
    session: Session,
    actor: Actor,
    project: SlicerProject,
    choices: Sequence[PartChoice],
    new_revisions: Mapping[UUID, UUID] | None = None,
) -> None:
    """Creates or reuses the confirmed parts and links the project's objects to them.

    Parts are only added, reused or given another quantity and kind, never removed.
    ``new_revisions`` are the ones the owner made for this same file, per part.
    """
    new_revisions = new_revisions or {}
    existing = library.parts_of(session, project.model_id)
    by_id = {part.part_id: part for part in existing}
    by_name = {part.name.casefold(): part for part in existing if part.name}
    unnamed = existing[0] if len(existing) == 1 and existing[0].name is None else None
    rows = object_rows(session, project.id)
    recorded = _recorded_revisions(session, project, rows)
    added: dict[str, UUID] = {}
    linked: set[str] = set()

    if any(key not in rows for choice in choices for key in choice.object_keys):
        raise InvalidInputError("One of these objects is not in this project.")

    chosen_keys = {key for choice in choices for key in choice.object_keys}

    if unnamed is not None and _holds_others(session, project, unnamed, chosen_keys):
        # It is another piece already, so it gets its own name before parts are added.
        name = parts.suggested_first_part_name(session, project.model_id, unnamed.part_id)
        library.rename_part(session, actor, unnamed.part_id, name)
        by_name[name.casefold()] = unnamed
        unnamed = None

    # A choice that points at the unnamed first part comes before new parts, which may take it.
    ordered = sorted(choices, key=lambda choice: choice.existing_part_id is None)

    for choice in ordered:
        name = choice.name.casefold()
        part: PartInfo | None = None  # None: a new part

        if choice.existing_part_id is not None:
            if choice.existing_part_id not in by_id:
                raise InvalidInputError("One of the chosen parts is not a part of this model.")

            part = by_id[choice.existing_part_id]
        elif name in by_name:
            part = by_name[name]
        elif name in added:
            revision_id = added[name]
        elif unnamed is not None:
            part = unnamed
        else:
            new = NewPart(
                project.model_id,
                choice.name,
                1 if choice.quantity is None else choice.quantity,
                choice.kind or PartKind.NEEDED,
            )
            part_id = library.add_part(session, actor, new)
            revision_id = added[name] = add_first_revision(session, actor, part_id)

        if part is not None:
            takes_unnamed = unnamed is not None and part.part_id == unnamed.part_id
            library.update_part(
                session,
                actor,
                part.part_id,
                name=choice.name if takes_unnamed else None,
                quantity=choice.quantity,
                kind=choice.kind,
            )

            if takes_unnamed:
                by_name[name] = part
                unnamed = None

        for key in choice.object_keys:
            if part is not None:
                # What the owner just said or what is recorded wins: the best revision can be
                # another shape than this one.
                known = new_revisions.get(part.part_id) or recorded.get((key, part.part_id))
                revision_id = known or revision_for_part(session, actor, part)

            rows[key].revision_id = revision_id
            linked.add(key)

    _refresh_plates(session, project.id, linked)


def _recorded_revisions(
    session: Session, project: SlicerProject, rows: Mapping[str, ProjectObject]
) -> dict[tuple[str, UUID], UUID]:
    """Per object and part, the revision that is known for it.

    Its own link counts most, then its shape in any file of the model, then what the other objects
    of that part in this project are.
    """
    linked = parts.linked_objects(session, project.model_id)
    refs = library.revision_refs(session, [row.revision_id for row in linked if row.revision_id])
    recorded: dict[tuple[str, UUID], UUID] = {}

    for key, row in rows.items():
        # From the weakest sign to the strongest, so the strongest one stays.
        in_project = [other for other in linked if other.project_id == project.id]
        same_shape = [other for other in linked if _looks_the_same(other, row)]
        itself = [other for other in in_project if other.key == key]

        for other in (*in_project, *same_shape, *itself):
            if ref := refs.get(other.revision_id) if other.revision_id else None:
                recorded[key, ref.part_id] = ref.revision_id

    return recorded


def _looks_the_same(first: ProjectObject, second: ProjectObject) -> bool:
    if first.fingerprint and second.fingerprint:
        return first.fingerprint == second.fingerprint

    return name_key(first.name) == name_key(second.name)


def _holds_others(
    session: Session, project: SlicerProject, part: PartInfo, chosen_keys: set[str]
) -> bool:
    """Whether the part has objects that these choices do not speak for."""
    others = [
        row
        for row in parts.linked_objects(session, project.model_id)
        if row.project_id != project.id or row.key not in chosen_keys
    ]
    refs = library.revision_refs(session, [row.revision_id for row in others if row.revision_id])

    return any(ref.part_id == part.part_id for ref in refs.values())


def link_all_to(session: Session, project: SlicerProject, best_revision_id: UUID) -> None:
    """The owner says everything in this project is the model's one part.

    Objects keep the revision they have, and the others join it. The best one is the last resort.
    """
    rows = object_rows(session, project.id)
    linked = {row.revision_id for row in rows.values() if row.revision_id}
    known = linked.pop() if len(linked) == 1 else project.revision_id
    revision_id = known or best_revision_id

    for row in rows.values():
        row.revision_id = row.revision_id or revision_id

    project.revision_id = project.revision_id or revision_id
    _refresh_plates(session, project.id, set(rows))


def _refresh_plates(session: Session, project_id: UUID, changed_keys: set[str]) -> None:
    """Only plates with a relinked object change; others may still hold an older version."""
    rows = object_rows(session, project_id)

    for plate in plates.project_plates(session, project_id):
        if changed_keys & set(plate.objects):
            refresh_plate(session, plate, rows)
            slice_contents.update_current_slice(session, plate)


def link_project(
    session: Session, actor: Actor, project: SlicerProject, choices: Sequence[PartChoice]
) -> None:
    """Linking objects later, for what a first confirmation left unassigned."""
    apply_choices(session, actor, project, choices)
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="parts.linked",
            target_type="model",
            target_id=project.model_id,
            target_label=project.display_name,
            summary=f"Linked objects of “{project.display_name}” to parts",
        ),
    )
