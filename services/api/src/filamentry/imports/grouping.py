"""The objects of a file grouped into likely parts, by shape and name."""

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from uuid import UUID

from filamentry.imports.objects import SeenObject
from filamentry.imports.values import normalised_name, object_stem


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
class OwnLink:
    """What the project already says about this very object, by its key and name."""

    part_id: UUID
    revision_id: UUID
    fits: bool  # False: the object has another shape now


@dataclass(frozen=True)
class ObjectGroup:
    """Objects that look like copies of one part."""

    name: str
    members: tuple[SeenObject, ...]
    fingerprint: str | None
    confidence: Confidence
    reasons: tuple[Reason, ...]
    existing_part_id: UUID | None = None
    # The revision already recorded for this shape or name, which is not always the best one.
    existing_revision_id: UUID | None = None
    change: PartChange = PartChange.NEW
    matched_by_shape: bool = False
    # The shape, or without shapes every name, was linked to the existing part before.
    has_recorded_link: bool = False
    # Per object key, for the objects that the project this file replaces has too.
    own_links: Mapping[str, OwnLink] = field(default_factory=dict)
    # Only the owner can say whether these are copies of one part. A changed shape alone is no such
    # doubt: that is a question about the revision.
    may_be_several_parts: bool = False
    # The name or this project says one part, but another part has the shape. No answer about a
    # changed part settles that.
    has_shape_of_other_part: bool = False

    @property
    def object_keys(self) -> tuple[str, ...]:
        return tuple(member.key for member in self.members)

    @property
    def object_names(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(member.name for member in self.members))

    @property
    def copies(self) -> int:
        return sum(member.copies for member in self.members)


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

    return with_unique_names([_group(members, shapes_per_name) for members in clusters.values()])


def with_unique_names(
    groups: Sequence[ObjectGroup], part_names: Collection[str] = ()
) -> list[ObjectGroup]:
    """``part_names`` are the model's own: a group proposed as a new part takes none of them."""
    unique = []
    used_names: set[str] = set()
    names_of_parts = {normalised_name(name) for name in part_names}

    for group in groups:
        name = group.name
        number = 1
        taken = used_names if group.existing_part_id else used_names | names_of_parts

        # Two different shapes under one name are two parts, so they need two names.
        while normalised_name(name) in taken:
            number += 1
            name = f"{group.name} ({number})"

        used_names.add(normalised_name(name))
        unique.append(replace(group, name=name))

    return unique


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

    may_be_several_parts = len(names) > 1 or name_is_shared

    if may_be_several_parts:
        confidence = Confidence.UNSURE
    elif not fingerprint and copies > 1:
        confidence = Confidence.LIKELY
    else:
        confidence = Confidence.CERTAIN

    return ObjectGroup(
        name=object_stem(members[0].name),
        members=tuple(members),
        fingerprint=fingerprint,
        confidence=confidence,
        reasons=tuple(reasons),
        may_be_several_parts=may_be_several_parts,
    )
