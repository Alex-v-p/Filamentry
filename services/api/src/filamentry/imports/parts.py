"""Which parts the objects of a file are.

Objects are grouped by shape and name, then compared with the parts the model already has.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.imports.models import ProjectObject, SlicerProject
from filamentry.imports.objects import SeenObject
from filamentry.imports.values import normalised_name, object_stem
from filamentry.library import service as library
from filamentry.library.contracts import NewRevision, PartInfo


class Confidence(StrEnum):
    CERTAIN = "certain"
    LIKELY = "likely"
    UNSURE = "unsure"


class ReasonCode(StrEnum):
    SAME_SHAPE = "same_shape"
    SAME_NAME = "same_name"
    SHAPE_UNKNOWN = "shape_unknown"
    DIFFERENT_NAMES = "different_names"  # one shape under several names
    NAME_HAS_OTHER_SHAPE = "name_has_other_shape"
    MATCHES_EXISTING_PART = "matches_existing_part"


class PartChange(StrEnum):
    NEW = "new"
    SAME = "same"
    CHANGED_SHAPE = "changed_shape"


@dataclass(frozen=True)
class Reason:
    code: ReasonCode
    count: int


@dataclass(frozen=True)
class ObjectGroup:
    """Objects that look like copies of one part."""

    name: str
    object_keys: tuple[str, ...]
    object_names: tuple[str, ...]
    copies: int
    fingerprint: str | None
    confidence: Confidence
    reasons: tuple[Reason, ...]
    existing_part_id: UUID | None = None
    change: PartChange = PartChange.NEW
    matched_by_shape: bool = False


def name_key(name: str) -> str:
    stem = object_stem(name)

    return normalised_name(stem) or stem.casefold()


def group_objects(seen: Sequence[SeenObject]) -> list[ObjectGroup]:
    """One group per shape; objects without a known shape are grouped by name."""
    clusters: defaultdict[tuple[str, str], list[SeenObject]] = defaultdict(list)

    for entry in seen:
        if entry.fingerprint:
            clusters["shape", entry.fingerprint].append(entry)
        else:
            clusters["name", name_key(entry.name)].append(entry)

    shapes_per_name: defaultdict[str, int] = defaultdict(int)

    for members in clusters.values():
        for key in {name_key(member.name) for member in members}:
            shapes_per_name[key] += 1

    groups = []
    used_names: set[str] = set()

    for members in clusters.values():
        group = _group(members, shapes_per_name)
        name = group.name
        number = 1

        # Two different shapes under one name are two parts, so they need two names.
        while normalised_name(name) in used_names:
            number += 1
            name = f"{group.name} ({number})"

        used_names.add(normalised_name(name))
        groups.append(replace(group, name=name))

    return groups


def _group(members: list[SeenObject], shapes_per_name: dict[str, int]) -> ObjectGroup:
    copies = sum(member.copies for member in members)
    fingerprint = members[0].fingerprint
    names = {name_key(member.name) for member in members}
    name_is_shared = any(shapes_per_name[name] > 1 for name in names)
    reasons = []

    if fingerprint and copies > 1:
        reasons.append(Reason(ReasonCode.SAME_SHAPE, copies))

    if len(names) == 1 and copies > 1:
        reasons.append(Reason(ReasonCode.SAME_NAME, copies))

    if len(names) > 1:
        reasons.append(Reason(ReasonCode.DIFFERENT_NAMES, len(names)))

    if not fingerprint:
        reasons.append(Reason(ReasonCode.SHAPE_UNKNOWN, copies))

    if name_is_shared:
        reasons.append(
            Reason(ReasonCode.NAME_HAS_OTHER_SHAPE, max(shapes_per_name[n] for n in names))
        )

    if len(names) > 1 or name_is_shared:
        confidence = Confidence.UNSURE
    elif not fingerprint and copies > 1:
        confidence = Confidence.LIKELY
    else:
        confidence = Confidence.CERTAIN

    return ObjectGroup(
        name=object_stem(members[0].name),
        object_keys=tuple(member.key for member in members),
        object_names=tuple(dict.fromkeys(member.name for member in members)),
        copies=copies,
        fingerprint=fingerprint,
        confidence=confidence,
        reasons=tuple(reasons),
    )


def match_existing(
    session: Session, model_id: UUID, groups: Sequence[ObjectGroup]
) -> list[ObjectGroup]:
    """Maps each group to a part the model has: by shape first, then by name."""
    parts = library.parts_of(session, model_id)
    rows = session.scalars(
        select(ProjectObject)
        .join(SlicerProject, SlicerProject.id == ProjectObject.project_id)
        .where(SlicerProject.model_id == model_id, ProjectObject.revision_id.is_not(None))
        .order_by(ProjectObject.id)
    ).all()
    refs = library.revision_refs(session, [row.revision_id for row in rows if row.revision_id])

    by_shape: dict[str, UUID] = {}
    by_name: dict[str, UUID] = {}
    shapes_of_part: defaultdict[UUID, set[str]] = defaultdict(set)

    for row in rows:
        ref = refs.get(row.revision_id) if row.revision_id else None

        if ref is None:
            continue

        by_name[name_key(row.name)] = ref.part_id

        if row.fingerprint:
            by_shape[row.fingerprint] = ref.part_id
            shapes_of_part[ref.part_id].add(row.fingerprint)

    # The names the owner gave the parts win over object names.
    by_name.update({name_key(part.name): part.part_id for part in parts if part.name})

    return [_matched(group, by_shape, by_name, shapes_of_part) for group in groups]


def _matched(
    group: ObjectGroup,
    by_shape: dict[str, UUID],
    by_name: dict[str, UUID],
    shapes_of_part: dict[UUID, set[str]],
) -> ObjectGroup:
    matches_part = (*group.reasons, Reason(ReasonCode.MATCHES_EXISTING_PART, 1))

    if group.fingerprint and group.fingerprint in by_shape:
        return replace(
            group,
            existing_part_id=by_shape[group.fingerprint],
            change=PartChange.SAME,
            matched_by_shape=True,
            confidence=Confidence.CERTAIN,
            reasons=matches_part,
        )

    part_id = by_name.get(name_key(group.name))

    if part_id is None:
        return group

    has_other_shape = bool(group.fingerprint) and bool(shapes_of_part.get(part_id))

    return replace(
        group,
        existing_part_id=part_id,
        change=PartChange.CHANGED_SHAPE if has_other_shape else PartChange.SAME,
        confidence=Confidence.UNSURE if has_other_shape else Confidence.LIKELY,
        reasons=matches_part,
    )


def proposal(groups: Sequence[ObjectGroup]) -> list[dict[str, Any]]:
    """The proposal as it is stored with the question."""
    return [
        {
            "name": group.name,
            "quantity": group.copies,
            "kind": "needed",
            "object_keys": list(group.object_keys),
            "object_names": list(group.object_names),
            "existing_part_id": str(group.existing_part_id) if group.existing_part_id else None,
            "change": group.change,
            "confidence": group.confidence,
            "reasons": [{"code": reason.code, "count": reason.count} for reason in group.reasons],
        }
        for group in groups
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
    """The revision in use, or the part's first one."""
    if part.best_revision is not None:
        return part.best_revision.revision_id

    return add_first_revision(session, actor, part.part_id)


def single_part_revision(session: Session, actor: Actor, model_id: UUID) -> UUID | None:
    """The revision of a model with exactly one part; None when the owner has to say which."""
    parts = library.parts_of(session, model_id)

    if len(parts) != 1:
        return None

    return revision_for_part(session, actor, parts[0])
