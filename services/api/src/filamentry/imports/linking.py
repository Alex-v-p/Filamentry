"""Linking the objects of a file to part revisions, automatically or as the owner says."""

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.errors import InvalidInputError
from filamentry.imports import history_changes, parts, plates, slice_contents
from filamentry.imports.contracts import FilamentChoice
from filamentry.imports.grouping import ObjectGroup, PartChange, name_key
from filamentry.imports.known_parts import linked_objects
from filamentry.imports.models import ProjectObject, SlicerProject
from filamentry.imports.objects import object_rows, refresh_plate
from filamentry.imports.open_questions import lock_model_to_file, settle_others
from filamentry.imports.parts import add_first_revision, revision_for_part
from filamentry.imports.values import plate_key
from filamentry.library import service as library
from filamentry.library.contracts import NewPart, PartInfo, PartKind, RevisionRef


@dataclass(frozen=True)
class LinkRules:
    """What the owner already said about this file.

    None of it says which objects are copies of one part, so ``link_groups`` still asks that.
    """

    target_revision_id: UUID | None = None  # the file was added to this revision
    added_revision_id: UUID | None = None  # the first revision of a part added for this file
    new_revisions: Mapping[UUID, UUID] = field(default_factory=dict)  # part -> changed revision
    # The owner saw that these parts have another shape here and keeps the revision they have.
    accepted_part_ids: Collection[UUID] = ()
    # "Add it to revision b" with another shape (E22): this revision gets the shape of the file.
    reshaped_revision_id: UUID | None = None
    is_new_model: bool = False  # made for this file, so the file says how many copies it needs
    # Files grouped into one model: a shape the model does not have yet is asked about.
    ask_unmatched: bool = False
    # The owner saw every shape and said which revision each object is. One that isn't here was
    # left out, and stays without a part.
    links: Mapping[str, UUID] | None = None
    # The figures are for another filament than the plate has.
    for_filaments: tuple[FilamentChoice, ...] | None = None

    @property
    def only_revision(self) -> UUID | None:
        """The one revision this file is about, when the owner named exactly one."""
        if named := self.added_revision_id or self.target_revision_id:
            return named

        return next(iter(self.new_revisions.values())) if len(self.new_revisions) == 1 else None


@dataclass(frozen=True)
class Links:
    revision_of_key: dict[str, UUID]
    open_groups: tuple[ObjectGroup, ...] = ()  # the owner has to say which parts these are
    # Per part the revision the owner named for this file. The answer about parts needs them.
    answered_revisions: Mapping[UUID, UUID] = field(default_factory=dict)
    suggested_part_id: UUID | None = None  # named by the owner, and not found in the file

    @property
    def complete(self) -> bool:
        return not self.open_groups


def link_groups(
    session: Session,
    actor: Actor,
    model_id: UUID,
    groups: Sequence[ObjectGroup],
    rules: LinkRules,
    project_revision_id: UUID | None = None,
) -> Links:
    """Links what is certain, and leaves everything else open.

    Certain is: the object's own link still fits, one group is the only one that can be a part, or
    the file holds one group and the owner said which part the file is. No answer to another
    question makes an unsure group certain.
    """
    if rules.links is not None:
        return Links(dict(rules.links), answered_revisions=dict(rules.new_revisions))

    named = [rules.target_revision_id, rules.added_revision_id, project_revision_id]
    refs = library.revision_refs(session, [revision_id for revision_id in named if revision_id])
    answered = dict(rules.new_revisions)

    for revision_id in (rules.target_revision_id, rules.added_revision_id):
        if revision_id is not None:
            answered[refs[revision_id].part_id] = revision_id

    linker = _Linker(
        session=session,
        actor=actor,
        model_parts={part.part_id: part for part in library.parts_of(session, model_id)},
        groups=groups,
        answered=answered,
        accepted=set(rules.accepted_part_ids),
        in_project=refs.get(project_revision_id) if project_revision_id else None,
    )

    has_other_piece = (
        rules.ask_unmatched
        and any(g.existing_part_id is None or g.change is not PartChange.SAME for g in groups)
        and bool(linked_objects(session, model_id))
    )
    part_id = None if has_other_piece else linker.part_of_whole_file()

    if part_id is not None:
        if rules.is_new_model and groups and groups[0].copies > 1:
            library.update_part(session, actor, part_id, quantity=groups[0].copies)

        return Links(linker.link_whole_file(part_id), answered_revisions=answered)

    return linker.link(added_revision_id=rules.added_revision_id)


@dataclass
class _Linker:
    session: Session
    actor: Actor
    model_parts: Mapping[UUID, PartInfo]
    groups: Sequence[ObjectGroup]
    answered: Mapping[UUID, UUID]
    accepted: set[UUID]
    in_project: RevisionRef | None

    def __post_init__(self) -> None:
        # Groups that can be a part, by position. A recorded link counts for more than a name.
        self.recorded_claims: defaultdict[UUID, set[int]] = defaultdict(set)
        self.claims: defaultdict[UUID, set[int]] = defaultdict(set)

        for index, group in enumerate(self.groups):
            if group.existing_part_id is not None:
                self.claims[group.existing_part_id].add(index)

                if group.has_recorded_link:
                    self.recorded_claims[group.existing_part_id].add(index)

            for link in group.own_links.values():
                self.claims[link.part_id].add(index)
                self.recorded_claims[link.part_id].add(index)

    def part_of_whole_file(self) -> UUID | None:
        """The part a file with at most one sure group is, if only one is possible."""
        if len(self.groups) > 1 or any(group.may_be_several_parts for group in self.groups):
            return None

        said = self.answered.keys() | self.accepted

        if said:
            return next(iter(said)) if len(said) == 1 else None

        if len(self.model_parts) != 1:
            return None

        is_changed = any(group.change is PartChange.CHANGED_SHAPE for group in self.groups)

        return None if is_changed else next(iter(self.model_parts))

    def link_whole_file(self, part_id: UUID) -> dict[str, UUID]:
        if not self.groups:
            return {}

        [group] = self.groups

        return {key: self._revision(part_id, group, key) for key in group.object_keys}

    def link(self, *, added_revision_id: UUID | None) -> Links:
        revision_of_key: dict[str, UUID] = {}
        open_groups = []

        for index, group in enumerate(self.groups):
            part_id = self._certain_part(index, group)

            if part_id is not None:
                found = {key: self._revision(part_id, group, key) for key in group.object_keys}
            else:
                found = self._own_links_that_hold(index, group)

            revision_of_key |= found

            if found.keys() != set(group.object_keys):
                open_groups.append(group)

        said = self.answered.keys() | self.accepted
        not_found = [part_id for part_id in said if not self.claims[part_id]]
        suggested = not_found[0] if len(not_found) == 1 else None
        differing = [group for group in open_groups if group.change is not PartChange.SAME]

        # A new part is the one thing in the file that differs, whatever it is called.
        if added_revision_id and len(differing) == 1 and not differing[0].may_be_several_parts:
            revision_of_key |= dict.fromkeys(differing[0].object_keys, added_revision_id)
            open_groups.remove(differing[0])

        return Links(revision_of_key, tuple(open_groups), self.answered, suggested)

    def _certain_part(self, index: int, group: ObjectGroup) -> UUID | None:
        part_id = group.existing_part_id

        if group.may_be_several_parts or part_id is None:
            return None

        if group.has_recorded_link:
            return part_id

        is_said = part_id in self.answered or part_id in self.accepted

        if (group.change is PartChange.SAME or is_said) and self._is_only_claim(index, part_id):
            return part_id

        return None

    def _is_only_claim(self, index: int, part_id: UUID) -> bool:
        """Whether no other group can be this part.

        One exception: of two shapes under one name, the object the project already has is it.
        """
        rivals = self.claims[part_id] - {index}
        own_names = {
            name_key(member.name)
            for member in self.groups[index].members
            if (link := self.groups[index].own_links.get(member.key)) and link.part_id == part_id
        }

        return all(
            rival not in self.recorded_claims[part_id]
            and own_names & {name_key(member.name) for member in self.groups[rival].members}
            for rival in rivals
        )

    def _own_links_that_hold(self, index: int, group: ObjectGroup) -> dict[str, UUID]:
        """The objects of an unsure group that the project already has, as far as still true."""
        held = {}

        for key, link in group.own_links.items():
            is_said = link.part_id in self.answered or link.part_id in self.accepted
            is_settled = is_said and not group.has_shape_of_other_part

            if is_settled and self._is_only_claim(index, link.part_id):
                held[key] = self.answered.get(link.part_id, link.revision_id)
            elif link.fits:
                held[key] = link.revision_id

        return held

    def _revision(self, part_id: UUID, group: ObjectGroup, key: str) -> UUID:
        others_are_recorded = all(
            self.groups[index].has_recorded_link and not self.groups[index].may_be_several_parts
            for index in self.claims[part_id]
        )

        # With another shape of the same part in the file, the new revision may be that one.
        if part_id in self.answered and (
            not group.has_recorded_link or group.existing_part_id != part_id or others_are_recorded
        ):
            return self.answered[part_id]

        own = group.own_links.get(key)

        if own and own.part_id == part_id:
            return own.revision_id

        if group.existing_part_id == part_id and group.existing_revision_id:
            return group.existing_revision_id

        if self.in_project and self.in_project.part_id == part_id:
            return self.in_project.revision_id

        return revision_for_part(self.session, self.actor, self.model_parts[part_id])


def suggest_answered_part(groups: Sequence[ObjectGroup], links: Links) -> list[ObjectGroup]:
    """Proposes the part the owner just named for the one group that it can be."""
    differing = [group for group in links.open_groups if group.change is not PartChange.SAME]
    unknown = [group for group in differing if group.existing_part_id is None]
    candidates = unknown or differing

    if links.suggested_part_id is None or len(candidates) != 1:
        return list(groups)

    return [
        replace(group, existing_part_id=links.suggested_part_id, change=PartChange.SAME)
        if group is candidates[0]
        else group
        for group in groups
    ]


@dataclass(frozen=True)
class AskedAbout:
    """What was known when the parts question of a file was asked."""

    keys: Collection[str] | None = None  # the objects of the file; None: all of the project
    revisions: Mapping[UUID, UUID] = field(default_factory=dict)  # part -> the owner's answer
    # The same per object, from a later file that has it too and still waits.
    later_revisions: Mapping[str, Mapping[UUID, UUID]] = field(default_factory=dict)
    # Objects that were linked until this file gave them another shape.
    earlier_links: Mapping[str, RevisionRef] = field(default_factory=dict)
    # Objects that a later file linked, or gave another shape. This answer is too late for them.
    outdated_keys: Collection[str] = ()
    plate_keys: Collection[str] | None = None  # the plates of the file; None: every plate

    def revision_for(self, key: str, part_id: UUID) -> UUID | None:
        return self.later_revisions.get(key, {}).get(part_id) or self.revisions.get(part_id)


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
    asked: AskedAbout | None = None,
) -> set[str]:
    """Creates or reuses the confirmed parts and links the project's objects to them.

    Parts are only added, reused or given another quantity and kind, never removed.
    ``asked`` is what the question of an import knew. Without it, any object can be linked again.
    Returns the objects that were linked.
    """
    asked = asked or AskedAbout()
    choices = _still_open(choices, asked.outdated_keys)
    existing = library.parts_of(session, project.model_id)
    by_id = {part.part_id: part for part in existing}
    by_name = {part.name.casefold(): part for part in existing if part.name}
    unnamed = existing[0] if len(existing) == 1 and existing[0].name is None else None
    rows = object_rows(session, project.id)
    itself, recorded = _recorded_revisions(session, project, rows)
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

    # A choice for the unnamed first part comes before new parts, which may take it. So does one
    # with objects that are that part already.
    ordered = sorted(
        choices,
        key=lambda choice: (
            choice.existing_part_id is None,
            unnamed is None
            or not any((key, unnamed.part_id) in itself for key in choice.object_keys),
        ),
    )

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
                # An object that already is this part keeps its revision. Else what the owner just
                # said or what is recorded wins: the best revision can be another shape.
                known = (
                    itself.get((key, part.part_id))
                    or asked.revision_for(key, part.part_id)
                    or _not_older(
                        recorded.get((key, part.part_id)),
                        asked.earlier_links.get(key),
                        part.part_id,
                    )
                )
                revision_id = known or revision_for_part(session, actor, part)

            rows[key].revision_id = revision_id
            linked.add(key)

    _refresh_plates(session, project.id, linked, asked.plate_keys)

    return linked


def _still_open(choices: Sequence[PartChoice], outdated_keys: Collection[str]) -> list[PartChoice]:
    """The choices without the objects a later file already speaks for."""
    still_open = []

    for choice in choices:
        keys = tuple(key for key in choice.object_keys if key not in outdated_keys)

        if keys == choice.object_keys:
            still_open.append(choice)
        elif keys:
            # The quantity counted the other objects too.
            quantity = choice.quantity if choice.existing_part_id is None else None
            still_open.append(replace(choice, object_keys=keys, quantity=quantity))

    return still_open


def _not_older(recorded: UUID | None, earlier: RevisionRef | None, part_id: UUID) -> UUID | None:
    """The later of two revisions of this part. Revision IDs rise with time."""
    known = [recorded, earlier.revision_id if earlier and earlier.part_id == part_id else None]

    return max((revision_id for revision_id in known if revision_id), default=None)


def _recorded_revisions(
    session: Session, project: SlicerProject, rows: Mapping[str, ProjectObject]
) -> tuple[dict[tuple[str, UUID], UUID], dict[tuple[str, UUID], UUID]]:
    """Per object and part: the revision it is linked to, and the one that is known for it.

    The latter goes by its shape in any file of the model, then by what the other objects of that
    part in this project are.
    """
    linked = linked_objects(session, project.model_id)
    refs = library.revision_refs(session, [row.revision_id for row in linked if row.revision_id])
    itself: dict[tuple[str, UUID], UUID] = {}
    recorded: dict[tuple[str, UUID], UUID] = {}

    for key, row in rows.items():
        if ref := refs.get(row.revision_id) if row.revision_id else None:
            itself[key, ref.part_id] = ref.revision_id

        # From the weakest sign to the strongest, so the strongest one stays.
        in_project = [other for other in linked if other.project_id == project.id]
        same_shape = [other for other in linked if _looks_the_same(other, row)]

        for other in (*in_project, *same_shape):
            if ref := refs.get(other.revision_id) if other.revision_id else None:
                recorded[key, ref.part_id] = ref.revision_id

    return itself, recorded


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
        for row in linked_objects(session, project.model_id)
        if row.project_id != project.id or row.key not in chosen_keys
    ]
    refs = library.revision_refs(session, [row.revision_id for row in others if row.revision_id])

    return any(ref.part_id == part.part_id for ref in refs.values())


def link_all_to(
    session: Session,
    project: SlicerProject,
    part_id: UUID,
    best_revision_id: UUID,
    asked: AskedAbout,
) -> set[str]:
    """The owner says everything in this file is the model's one part.

    Objects keep the revision they have, and the others join it. The best one is the last resort.
    Returns the objects of the file.
    """
    rows = {
        key: row
        for key, row in object_rows(session, project.id).items()
        if key not in asked.outdated_keys and (asked.keys is None or key in asked.keys)
    }
    linked = {row.revision_id for row in rows.values() if row.revision_id}
    known = (linked.pop() if len(linked) == 1 else project.revision_id) or best_revision_id

    for key, row in rows.items():
        if row.revision_id is None:
            earlier = asked.earlier_links.get(key)
            revision_id = asked.revision_for(key, part_id) or known
            row.revision_id = max(revision_id, earlier.revision_id if earlier else revision_id)

    project.revision_id = project.revision_id or next(iter(asked.revisions.values()), None) or known
    _refresh_plates(session, project.id, set(rows), asked.plate_keys)

    return set(rows)


def _refresh_plates(
    session: Session,
    project_id: UUID,
    changed_keys: set[str],
    plate_keys: Collection[str] | None = None,
) -> None:
    """Only plates with a relinked object change; others may still hold an older version.

    So does a plate that the answered file (with ``plate_keys``) does not have, unless it was
    waiting for this answer too.
    """
    rows = object_rows(session, project_id)

    for plate in plates.project_plates(session, project_id):
        changed = changed_keys & set(plate.objects)
        is_in_file = plate_keys is None or plate_key(plate.slicer_plate_id) in plate_keys
        was_waiting = any(rows[key].name in plate.unassigned_objects for key in changed)

        if changed and (is_in_file or was_waiting):
            refresh_plate(session, plate, rows)
            slice_contents.update_current_slice(session, plate)


def link_project(
    session: Session, actor: Actor, project: SlicerProject, choices: Sequence[PartChoice]
) -> None:
    """Linking objects later, for what a first confirmation left unassigned."""
    lock_model_to_file(session, project.model_id)
    before = history_changes.state_of(session, project.model_id)
    linked = apply_choices(session, actor, project, choices)
    settle_others(session, project, linked)
    history_changes.record_parts_answer(session, actor, project, before)
