"""Which parts of a model the grouped objects of a file are, and the revisions they link to."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.imports.grouping import (
    Confidence,
    ObjectGroup,
    PartChange,
    Reason,
    ReasonCode,
    name_key,
    with_unique_names,
)
from filamentry.imports.models import ProjectObject, SlicerProject
from filamentry.imports.objects import SeenObject
from filamentry.imports.values import object_stem
from filamentry.library import service as library
from filamentry.library.contracts import NewRevision, PartInfo, PartKind


@dataclass(frozen=True)
class Recorded:
    """The part, and the revision of it, that an earlier file's object was linked to."""

    part_id: UUID
    revision_id: UUID | None


# The links of one shape, per object key and name, the strongest one last.
ShapeLinks = dict[tuple[str, str], Recorded]


@dataclass
class Known:
    """What the model's files and parts already say about objects."""

    by_shape: defaultdict[str, ShapeLinks] = field(default_factory=lambda: defaultdict(dict))
    by_name: dict[str, Recorded] = field(default_factory=dict)
    shapes_of_part: defaultdict[UUID, set[str]] = field(default_factory=lambda: defaultdict(set))
    names_of_part: defaultdict[UUID, set[str]] = field(default_factory=lambda: defaultdict(set))


def match_existing(
    session: Session,
    model_id: UUID,
    groups: Sequence[ObjectGroup],
    project_id: UUID | None = None,
) -> list[ObjectGroup]:
    """Maps each group to a part the model has: by shape first, then by name.

    The links of ``project_id``, when the file is a new version of it, win over the others.
    """
    parts = library.parts_of(session, model_id)
    rows = sorted(linked_objects(session, model_id), key=lambda row: row.project_id == project_id)
    refs = library.revision_refs(session, [row.revision_id for row in rows if row.revision_id])

    known = Known()

    for row in rows:
        ref = refs.get(row.revision_id) if row.revision_id else None

        if ref is None:
            continue

        recorded = Recorded(ref.part_id, ref.revision_id)
        name = name_key(row.name)
        known.by_name[name] = recorded
        known.names_of_part[ref.part_id].add(name)

        if row.fingerprint:
            links = known.by_shape[row.fingerprint]
            # Taken out first, so that the latest link is also the last one.
            links.pop((row.key, name), None)
            links[row.key, name] = recorded
            known.shapes_of_part[ref.part_id].add(row.fingerprint)

    # The names the owner gave the parts win over object names.
    for part in parts:
        if not part.name:
            continue

        key = name_key(part.name)
        known.names_of_part[part.part_id].add(key)

        if key not in known.by_name or known.by_name[key].part_id != part.part_id:
            known.by_name[key] = Recorded(part.part_id, None)

    return with_unique_names([piece for group in groups for piece in _matched(group, known)])


def linked_objects(session: Session, model_id: UUID) -> list[ProjectObject]:
    """Every object of the model's files that is linked to a part, oldest first."""
    statement = (
        select(ProjectObject)
        .join(SlicerProject, SlicerProject.id == ProjectObject.project_id)
        .where(SlicerProject.model_id == model_id, ProjectObject.revision_id.is_not(None))
        .order_by(ProjectObject.id)
    )

    return list(session.scalars(statement))


def _matched(group: ObjectGroup, known: Known) -> list[ObjectGroup]:
    """The group as the model knows it: split up when its shape is linked to several parts."""
    links = known.by_shape.get(group.fingerprint) if group.fingerprint else None

    if not links:
        return [_matched_by_name(group, known)]

    if len({recorded.part_id for recorded in links.values()}) > 1:
        return _split_by_link(group, links, known)

    return [_as_recorded_shape(group, list(links.values())[-1], known)]


def _split_by_link(group: ObjectGroup, links: ShapeLinks, known: Known) -> list[ObjectGroup]:
    """Each object follows its own link. Those that cannot be placed stay a question."""
    placed: defaultdict[Recorded | None, list[SeenObject]] = defaultdict(list)

    for member in group.members:
        placed[_link_of(member, links)].append(member)

    pieces = []

    for recorded, members in placed.items():
        piece = replace(group, name=object_stem(members[0].name), members=tuple(members))

        if recorded is None:
            pieces.append(replace(piece, confidence=Confidence.UNSURE, may_be_several_parts=True))
        else:
            pieces.append(_as_recorded_shape(replace(piece, reasons=()), recorded, known))

    return pieces


def _link_of(member: SeenObject, links: ShapeLinks) -> Recorded | None:
    """The object's own link, else that of its name when the name means one part only."""
    name = name_key(member.name)

    if itself := links.get((member.key, name)):
        return itself

    same_name = [recorded for (_, other), recorded in links.items() if other == name]

    if len({recorded.part_id for recorded in same_name}) != 1:
        return None

    return same_name[-1]


def _as_recorded_shape(group: ObjectGroup, recorded: Recorded, known: Known) -> ObjectGroup:
    is_new_name = _has_unconfirmed_name(group, recorded.part_id, known)

    return replace(
        group,
        existing_part_id=recorded.part_id,
        existing_revision_id=recorded.revision_id,
        change=PartChange.SAME,
        matched_by_shape=True,
        confidence=Confidence.UNSURE if is_new_name else Confidence.CERTAIN,
        may_be_several_parts=is_new_name,
        reasons=(*group.reasons, Reason(ReasonCode.MATCHES_EXISTING_PART, 1)),
    )


def _matched_by_name(group: ObjectGroup, known: Known) -> ObjectGroup:
    named = known.by_name.get(name_key(group.name))

    if named is None:
        return group

    has_other_shape = bool(group.fingerprint) and bool(known.shapes_of_part.get(named.part_id))
    name_is_shared = any(reason.code is ReasonCode.NAME_HAS_OTHER_SHAPE for reason in group.reasons)
    may_be_several_parts = name_is_shared or _has_unconfirmed_name(group, named.part_id, known)

    return replace(
        group,
        existing_part_id=named.part_id,
        existing_revision_id=named.revision_id,
        change=PartChange.CHANGED_SHAPE if has_other_shape else PartChange.SAME,
        confidence=(
            Confidence.UNSURE if has_other_shape or may_be_several_parts else Confidence.LIKELY
        ),
        may_be_several_parts=may_be_several_parts,
        reasons=(*group.reasons, Reason(ReasonCode.MATCHES_EXISTING_PART, 1)),
    )


def _has_unconfirmed_name(group: ObjectGroup, part_id: UUID, known: Known) -> bool:
    """Whether one of several names was never linked to this part, so it may be another one."""
    names = {name_key(member.name) for member in group.members}

    return len(names) > 1 and not names <= known.names_of_part.get(part_id, set())


def proposal(
    session: Session, model_id: UUID, groups: Sequence[ObjectGroup]
) -> list[dict[str, Any]]:
    """The proposal as it is stored with the question.

    A part the model already has keeps its quantity and kind: a file can hold only a few of them.
    """
    existing = {part.part_id: part for part in library.parts_of(session, model_id) if part.name}
    known = [
        existing.get(group.existing_part_id) if group.existing_part_id else None for group in groups
    ]

    return [
        {
            "name": group.name,
            "quantity": part.quantity if part else group.copies,
            "kind": part.kind if part else PartKind.NEEDED,
            "object_keys": list(group.object_keys),
            "object_names": list(group.object_names),
            "existing_part_id": str(group.existing_part_id) if group.existing_part_id else None,
            "change": group.change,
            "confidence": group.confidence,
            "reasons": [{"code": reason.code, "count": reason.count} for reason in group.reasons],
        }
        for group, part in zip(groups, known, strict=True)
    ]


def add_first_revision(session: Session, actor: Actor, part_id: UUID) -> UUID:
    return library.add_revision(session, actor, NewRevision(part_id=part_id, label="v1"))


def add_next_revision(session: Session, actor: Actor, model_id: UUID, part_id: UUID) -> UUID:
    """A new revision of one part, labelled after the ones it has."""
    context = library.model_context(session, model_id)
    labels = {
        revision.ref.revision_label
        for part in context.parts
        if part.part_id == part_id
        for revision in part.revisions
    }
    number = len(labels) + 1

    while f"v{number}" in labels:
        number += 1

    return library.add_revision(session, actor, NewRevision(part_id=part_id, label=f"v{number}"))


def revision_for_part(session: Session, actor: Actor, part: PartInfo) -> UUID:
    """The revision in use, else the part's newest one; a first one only when it has none."""
    if part.best_revision is not None:
        return part.best_revision.revision_id

    # A part whose revisions all failed has no best one, but must not get a second "v1".
    context = library.model_context(session, part.model_id)
    revisions = [
        revision.ref.revision_id
        for entry in context.parts
        if entry.part_id == part.part_id
        for revision in entry.revisions
    ]

    if revisions:
        return max(revisions)

    return add_first_revision(session, actor, part.part_id)


def suggested_first_part_name(session: Session, model_id: UUID, part_id: UUID) -> str:
    """A name for the unnamed first part: its object's, else the model's."""
    rows = linked_objects(session, model_id)
    refs = library.revision_refs(session, [row.revision_id for row in rows if row.revision_id])

    for row in rows:
        ref = refs.get(row.revision_id) if row.revision_id else None

        if ref is not None and ref.part_id == part_id:
            return object_stem(row.name)

    return library.model_context(session, model_id).name


def single_part_revision(session: Session, actor: Actor, model_id: UUID) -> UUID | None:
    """The revision of a model with exactly one part; None when the owner has to say which."""
    parts = library.parts_of(session, model_id)

    if len(parts) != 1:
        return None

    return revision_for_part(session, actor, parts[0])
