"""Which parts of a model the grouped objects of a file are, going by what is recorded.

Matching only describes: whether a match is certain enough to apply is decided in ``linking``.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports import plates
from filamentry.imports.grouping import (
    Confidence,
    ObjectGroup,
    OwnLink,
    PartChange,
    Reason,
    ReasonCode,
    name_key,
    with_unique_names,
)
from filamentry.imports.models import ProjectObject, SlicerProject
from filamentry.imports.objects import SeenObject, object_rows
from filamentry.imports.upload_order import in_upload_order
from filamentry.imports.values import object_stem
from filamentry.library import service as library


@dataclass(frozen=True)
class Recorded:
    """An object of one of the model's files, and the part revision it was linked to."""

    key: str
    name: str
    fingerprint: str | None
    part_id: UUID
    revision_id: UUID
    age: int  # position of its project in upload order; the newest file has the highest
    is_own: bool  # on a plate of the project that this file is a new version of


@dataclass
class Known:
    """What the model's files and parts already say about objects."""

    own: dict[str, Recorded] = field(default_factory=dict)  # per object key
    by_shape: defaultdict[str, list[Recorded]] = field(default_factory=lambda: defaultdict(list))
    by_name: defaultdict[str, list[Recorded]] = field(default_factory=lambda: defaultdict(list))
    part_of_part_name: dict[str, UUID] = field(default_factory=dict)
    parts_with_shape: set[UUID] = field(default_factory=set)
    has_shapes: bool = False  # the model has a file with meshes

    def parts_of_name(self, name: str) -> set[UUID]:
        found = {recorded.part_id for recorded in self.by_name.get(name, [])}

        if name in self.part_of_part_name:
            found.add(self.part_of_part_name[name])

        return found

    def newest_own_revision(self, part_id: UUID) -> UUID | None:
        return max(
            (link.revision_id for link in self.own.values() if link.part_id == part_id),
            default=None,
        )


def match_existing(
    session: Session,
    model_id: UUID,
    groups: Sequence[ObjectGroup],
    project_id: UUID | None = None,
) -> list[ObjectGroup]:
    """Maps each group to a part the model has: by shape first, then by name.

    ``project_id`` is the project the file is a new version of. Its links win over the others. A
    group whose objects are known as several parts is split up.
    """
    known = _what_is_known(session, model_id, project_id)
    matched = [
        replace(piece, own_links=_own_links(piece, known))
        for group in groups
        for piece in _matched(group, known)
    ]
    part_names = [part.name for part in library.parts_of(session, model_id) if part.name]

    return with_unique_names(matched, part_names)


def linked_objects(session: Session, model_id: UUID) -> list[ProjectObject]:
    """Every object of the model's files that is linked to a part, oldest first."""
    statement = (
        select(ProjectObject)
        .join(SlicerProject, SlicerProject.id == ProjectObject.project_id)
        .where(SlicerProject.model_id == model_id, ProjectObject.revision_id.is_not(None))
        .order_by(ProjectObject.id)
    )

    return list(session.scalars(statement))


def holds_newer_revision(session: Session, project: SlicerProject, revision_id: UUID) -> bool:
    """Whether the project already went on to a later revision of the same part.

    Revision IDs rise with time.
    """
    held = {row.revision_id for row in object_rows(session, project.id).values()}
    held |= {project.revision_id, revision_id}
    refs = library.revision_refs(session, [held_id for held_id in held if held_id])
    part_id = refs[revision_id].part_id

    return any(ref.part_id == part_id and ref.revision_id > revision_id for ref in refs.values())


def _what_is_known(session: Session, model_id: UUID, project_id: UUID | None) -> Known:
    rows = linked_objects(session, model_id)
    refs = library.revision_refs(session, [row.revision_id for row in rows if row.revision_id])
    own_keys = _keys_in_use(session, project_id) if project_id else set()
    projects = session.scalars(select(SlicerProject).where(SlicerProject.model_id == model_id))
    ages = {project.id: age for age, project in enumerate(in_upload_order(session, list(projects)))}
    known = Known(has_shapes=_has_meshes(session, model_id))

    for row in rows:
        ref = refs.get(row.revision_id) if row.revision_id else None

        if ref is None:
            continue

        recorded = Recorded(
            key=row.key,
            name=name_key(row.name),
            fingerprint=row.fingerprint,
            part_id=ref.part_id,
            revision_id=ref.revision_id,
            age=ages[row.project_id],
            is_own=row.project_id == project_id and row.key in own_keys,
        )
        known.by_name[recorded.name].append(recorded)

        if recorded.is_own:
            known.own[recorded.key] = recorded

        if row.fingerprint:
            known.by_shape[row.fingerprint].append(recorded)
            known.parts_with_shape.add(ref.part_id)

    for part in library.parts_of(session, model_id):
        if part.name:
            known.part_of_part_name[name_key(part.name)] = part.part_id

    return known


def _has_meshes(session: Session, model_id: UUID) -> bool:
    statement = select(SlicerProject.id).where(
        SlicerProject.model_id == model_id, SlicerProject.fingerprint.is_not(None)
    )

    return session.scalar(statement.limit(1)) is not None


def _keys_in_use(session: Session, project_id: UUID) -> set[str]:
    """The project's objects, without those that a later version of the file no longer had."""
    on_plates = {
        key for plate in plates.project_plates(session, project_id) for key in plate.objects
    }

    return on_plates or set(object_rows(session, project_id))


def _own_links(group: ObjectGroup, known: Known) -> dict[str, OwnLink]:
    links = {}

    for member in group.members:
        if recorded := _own_record(member, known):
            has_other_shape = bool(
                member.fingerprint
                and recorded.fingerprint
                and member.fingerprint != recorded.fingerprint
            )
            # A shape that changed is at least as new as anything the project has of this part.
            newest = known.newest_own_revision(recorded.part_id) if has_other_shape else None
            links[member.key] = OwnLink(
                recorded.part_id, newest or recorded.revision_id, fits=not has_other_shape
            )

    return links


def _own_record(member: SeenObject, known: Known) -> Recorded | None:
    recorded = known.own.get(member.key)

    return recorded if recorded and recorded.name == name_key(member.name) else None


def _matched(group: ObjectGroup, known: Known) -> list[ObjectGroup]:
    """The group as the model knows it, in one piece per part when it is known as several."""
    links = known.by_shape.get(group.fingerprint, []) if group.fingerprint else []

    if not links:
        # An unknown name next to a known one: the whole group may still be that one part.
        pieces = _split(group, lambda member: _part_by_name(member, known), minimum_parts=2)

        return [_matched_by_name(piece, known) for piece in pieces]

    pieces = _split(group, lambda member: _part_by_shape(member, links, known))
    matched = []

    for piece in pieces:
        part_id = _part_by_shape(piece.members[0], links, known)
        of_part = [link for link in links if link.part_id == part_id]

        if of_part:
            by_shape = _matched_by_shape(piece, of_part, known)
            # Next to another part with this shape, an unknown name can be either.
            is_doubtful = len(pieces) > 1 and _has_unknown_name(piece, by_shape, known)
            matched.append(_unsure(by_shape) if is_doubtful else by_shape)
        elif part_id is not None:
            named = replace(_matched_by_name(piece, known), has_shape_of_other_part=True)
            matched.append(_unsure(named))
        else:
            matched.append(_unsure(piece))

    return matched


def _has_unknown_name(piece: ObjectGroup, matched: ObjectGroup, known: Known) -> bool:
    return any(
        matched.existing_part_id not in known.parts_of_name(name_key(member.name))
        for member in piece.members
    )


def _split(
    group: ObjectGroup, part_of: Callable[[SeenObject], UUID | None], minimum_parts: int = 1
) -> list[ObjectGroup]:
    """One piece per part, and one for the objects that point at none."""
    members_of: defaultdict[UUID | None, list[SeenObject]] = defaultdict(list)

    for member in group.members:
        members_of[part_of(member)].append(member)

    if len(members_of) == 1 or len(members_of.keys() - {None}) < minimum_parts:
        return [group]

    # Counts of the whole group say nothing about a piece.
    kept_reasons = tuple(
        reason for reason in group.reasons if reason.code is ReasonCode.NAME_HAS_OTHER_SHAPE
    )

    return [
        replace(
            group,
            name=object_stem(members[0].name),
            members=tuple(members),
            reasons=kept_reasons,
            may_be_several_parts=part_id is None or bool(kept_reasons),
        )
        for part_id, members in members_of.items()
    ]


def _the_only_part(links: Iterable[Recorded]) -> UUID | None:
    part_ids = {link.part_id for link in links}

    return part_ids.pop() if len(part_ids) == 1 else None


def _part_by_shape(member: SeenObject, links: Sequence[Recorded], known: Known) -> UUID | None:
    """Of the parts with this shape: the object's own link, else what its name says.

    A name that belongs to a part without this shape points at that part.
    """
    own = _own_record(member, known)

    if own and own.fingerprint == member.fingerprint:
        return own.part_id

    same_name = [link for link in links if link.name == name_key(member.name)]
    same_key = [link for link in same_name if link.key == member.key]

    return (
        _the_only_part(same_key)
        or _the_only_part(same_name)
        or _part_by_name(member, known)
        or (None if same_name else _the_only_part(links))
    )


def _part_by_name(member: SeenObject, known: Known) -> UUID | None:
    if own := _own_record(member, known):
        return own.part_id

    part_ids = known.parts_of_name(name_key(member.name))

    return next(iter(part_ids)) if len(part_ids) == 1 else None


def _newest(links: Iterable[Recorded]) -> UUID | None:
    """The project's own revision when it has one, else the one in the newest file."""
    newest = max(links, key=lambda link: (link.is_own, link.age, link.revision_id), default=None)

    return newest.revision_id if newest else None


def _unsure(group: ObjectGroup) -> ObjectGroup:
    return replace(group, confidence=Confidence.UNSURE, may_be_several_parts=True)


def _matched_by_shape(group: ObjectGroup, links: Sequence[Recorded], known: Known) -> ObjectGroup:
    """``links`` are those of this shape to one part."""
    part_id = links[0].part_id
    revision_id = _newest(links)
    newest_own = known.newest_own_revision(part_id)
    itself = [_own_record(member, known) for member in group.members]
    is_unchanged = all(own and own.fingerprint == group.fingerprint for own in itself)
    # The project has a later shape of this part: going back to this one is for the owner to say.
    goes_back = (
        not is_unchanged
        and newest_own is not None
        and revision_id is not None
        and newest_own > revision_id
    )
    is_other_part_here = any(own and own.part_id != part_id for own in itself)
    is_unsure = is_other_part_here or _has_name_of_other_part(group, part_id, known)

    return replace(
        group,
        existing_part_id=part_id,
        existing_revision_id=newest_own if goes_back else revision_id,
        change=PartChange.CHANGED_SHAPE if goes_back else PartChange.SAME,
        matched_by_shape=not goes_back,
        has_recorded_link=not goes_back,
        confidence=Confidence.UNSURE if is_unsure or goes_back else Confidence.CERTAIN,
        may_be_several_parts=is_unsure,
        has_shape_of_other_part=is_other_part_here,
        reasons=(*group.reasons, Reason(ReasonCode.MATCHES_EXISTING_PART, 1)),
    )


def _matched_by_name(group: ObjectGroup, known: Known) -> ObjectGroup:
    candidates = [_part_by_name(member, known) for member in group.members]
    part_id = next((candidate for candidate in candidates if candidate), None)
    # Several parts go by this name. The one the owner gave it to is only a proposal.
    is_ambiguous = part_id is None and any(
        known.parts_of_name(name_key(member.name)) for member in group.members
    )

    if is_ambiguous:
        part_id = known.part_of_part_name.get(name_key(group.name))

    if part_id is None:
        return _unsure(group) if is_ambiguous else group

    names = {name_key(member.name) for member in group.members}
    links = [link for name in names for link in known.by_name.get(name, [])]
    links = [link for link in links if link.part_id == part_id]
    # A name alone does not vouch for a shape in a model that has shapes: the part's own one can be
    # forgotten when its object changed.
    has_other_shape = bool(group.fingerprint) and (
        part_id in known.parts_with_shape or (known.has_shapes and not links)
    )
    may_be_several_parts = (
        is_ambiguous or _has_shared_name(group) or _has_name_of_other_part(group, part_id, known)
    )

    return replace(
        group,
        existing_part_id=part_id,
        existing_revision_id=known.newest_own_revision(part_id) or _newest(links),
        change=PartChange.CHANGED_SHAPE if has_other_shape else PartChange.SAME,
        has_recorded_link=not group.fingerprint and names == {link.name for link in links},
        confidence=(
            Confidence.UNSURE if has_other_shape or may_be_several_parts else Confidence.LIKELY
        ),
        may_be_several_parts=may_be_several_parts,
        reasons=(*group.reasons, Reason(ReasonCode.MATCHES_EXISTING_PART, 1)),
    )


def _has_shared_name(group: ObjectGroup) -> bool:
    return any(reason.code is ReasonCode.NAME_HAS_OTHER_SHAPE for reason in group.reasons)


def _has_name_of_other_part(group: ObjectGroup, part_id: UUID, known: Known) -> bool:
    """Whether a name speaks against this part.

    One of several names that was never linked to it may be another part. A single unknown name is
    a renamed object, unless that name belongs to other parts only.
    """
    names = {name_key(member.name) for member in group.members}
    strange = {name for name in names if part_id not in known.parts_of_name(name)}

    return bool(strange) and (len(names) > 1 or any(known.parts_of_name(name) for name in strange))
