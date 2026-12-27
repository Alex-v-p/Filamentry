"""Rows 1 to 4, 15, 17, 19 and 22: the shapes on the plate and how they lie there."""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

from filamentry.imports.figures.facts import NONE, Placement, PlateFacts, PlateObject, Vector
from filamentry.imports.figures.findings import Difference, Findings, ShapeReading
from filamentry.imports.figures.rows import Row

_SCALE_TOLERANCE = Decimal("0.0001")
# The distance between two directions that are 0.1 degrees apart.
_DOWN_TOLERANCE = Decimal("0.001746")


@dataclass(frozen=True)
class _Pair:
    now: PlateObject
    made_for: PlateObject


def compare_objects(
    findings: Findings, now: PlateFacts, made_for: PlateFacts, *, are_two_files: bool = False
) -> ShapeReading:
    """Notes what differs. Says apart whether a shape that a file has couldn't be read."""
    leaves_out = now.leaves_objects_out or made_for.leaves_objects_out

    if are_two_files and leaves_out and not now.objects and not made_for.objects:
        return ShapeReading.NOT_READ_IN_BOTH

    if not now.objects or not made_for.objects:
        _note_missing(findings, Row.SHAPE, now.objects, made_for.objects)

        return ShapeReading.READ

    objects_now, objects_then, is_size_unknown = _without_undivided(
        findings, now.objects, made_for.objects
    )
    pairs, extra_now, extra_made_for = _paired(objects_now, objects_then)
    unread_here = False
    unread_there = False

    for pair in pairs:
        if same_shape(pair.now, pair.made_for):
            _compare_placed(findings, pair)
            continue

        if (pair.now.shape and pair.made_for.shape) or _is_other_shape(pair.now, pair.made_for):
            if pair.now.is_size_unknown:
                is_size_unknown = True
            else:
                findings.differences.append(Difference(Row.SHAPE))
        elif _are_other_revisions(pair):
            # Without shapes to compare, another revision is another shape.
            findings.differences.append(Difference(Row.SHAPE, key="revision"))
        elif pair.now.unread_in is None and pair.made_for.unread_in is None:
            _note_missing(findings, Row.SHAPE, pair.now.shape, pair.made_for.shape)

        unread_here |= pair.now.unread_in is not None
        unread_there |= pair.made_for.unread_in is not None
        _compare_copies(findings, pair)

    if extra_now or extra_made_for:
        findings.differences.append(Difference(Row.SHAPE, key="objects"))

    if unread_here and unread_there:
        return ShapeReading.NOT_READ_IN_BOTH

    if unread_here:
        return ShapeReading.NOT_READ_HERE

    if unread_there:
        return ShapeReading.NOT_READ_THERE

    return ShapeReading.SIZE_UNKNOWN if is_size_unknown else ShapeReading.READ


def same_shape(now: PlateObject, made_for: PlateObject) -> bool:
    """Equal without the scale, or as it lies on the plate, or accepted by the owner."""
    if now.shape is None or made_for.shape is None:
        return now.unread_in is not None and now.unread_in == made_for.unread_in

    if made_for.shape in {now.shape, *now.accepted} or now.shape in made_for.accepted:
        return True

    placed_now = {one.placed_shape for one in now.placements if one.placed_shape}
    placed_then = {one.placed_shape for one in made_for.placements if one.placed_shape}

    return bool(placed_then & (placed_now | now.accepted))


def _without_undivided(
    findings: Findings, now: Sequence[PlateObject], made_for: Sequence[PlateObject]
) -> tuple[list[PlateObject], list[PlateObject], bool]:
    """Compares each part of which one side only knows the total, and leaves it out of the rest.

    How many there are of each shape isn't known then, so only another total is a difference. Also
    returns whether a shape differs whose size nobody knows.
    """
    objects_now, objects_then = _by_part(now), _by_part(made_for)
    compared = set()
    is_size_unknown = False

    for key in objects_now.keys() & objects_then.keys():
        here, there = objects_now[key], objects_then[key]

        if not _is_undivided(here, there) and not _is_undivided(there, here):
            continue

        compared.add(key)
        copies = [sum(one.copies for one in side) for side in (here, there)]

        if any(_is_other_shape(one, other) for one in here for other in there):
            if any(one.is_size_unknown for one in here):
                is_size_unknown = True
            else:
                findings.differences.append(Difference(Row.SHAPE))
        else:
            _note_missing(findings, Row.SHAPE, here[0].shape, there[0].shape)

        if copies[0] != copies[1]:
            findings.differences.append(Difference(Row.COPIES, str(copies[0]), str(copies[1])))

    return (
        [one for one in now if (one.part, one.revision) not in compared],
        [one for one in made_for if (one.part, one.revision) not in compared],
        is_size_unknown,
    )


def _by_part(
    objects: Sequence[PlateObject],
) -> dict[tuple[str | None, str | None], list[PlateObject]]:
    by_part: dict[tuple[str | None, str | None], list[PlateObject]] = {}

    for one in objects:
        if one.revision is not None:
            by_part.setdefault((one.part, one.revision), []).append(one)

    return by_part


def _is_undivided(total: Sequence[PlateObject], objects: Sequence[PlateObject]) -> bool:
    is_total = len(total) == 1 and total[0].shape is None and total[0].unread_in is None

    return is_total and len(objects) > 1 and all(one.shape is not None for one in objects)


def _is_other_shape(one: PlateObject, other: PlateObject) -> bool:
    """A total knows which shapes it is about, and one of these isn't among them."""
    total, known = (one, other) if one.shape is None else (other, one)

    if total.shape or total.unread_in or not total.accepted or known.shape is None:
        return False

    placed = {place.placed_shape for place in known.placements}

    return not {known.shape, *placed, *known.accepted} & total.accepted


def _are_other_revisions(pair: _Pair) -> bool:
    revisions = {pair.now.revision, pair.made_for.revision}

    return None not in revisions and len(revisions) == 2


def _paired(
    now: Sequence[PlateObject], made_for: Sequence[PlateObject]
) -> tuple[list[_Pair], list[PlateObject], list[PlateObject]]:
    """Pairs the objects by shape, then by part, then in their order."""
    left = _merged(now)
    right = _merged(made_for)
    pairs: list[_Pair] = []

    def pair_up(is_alike: Callable[[PlateObject, PlateObject], bool]) -> None:
        for one in list(left):
            other = next((candidate for candidate in right if is_alike(one, candidate)), None)

            if other is not None:
                pairs.append(_Pair(one, other))
                left.remove(one)
                right.remove(other)

    pair_up(lambda one, other: one.part == other.part and same_shape(one, other))
    pair_up(same_shape)
    pair_up(lambda one, other: one.part is not None and one.part == other.part)
    pair_up(lambda one, other: True)

    return pairs, left, right


def _merged(objects: Sequence[PlateObject]) -> list[PlateObject]:
    """Objects of one shape that are otherwise equal are copies of each other."""
    merged: list[PlateObject] = []

    for entry in objects:
        for index, other in enumerate(merged):
            if replace(entry, placements=(), name=None) == replace(
                other, placements=(), name=None
            ) and (entry.shape or entry.part):
                merged[index] = replace(other, placements=(*other.placements, *entry.placements))
                break
        else:
            merged.append(entry)

    return merged


def _compare_placed(findings: Findings, pair: _Pair) -> None:
    """Rows 2 to 4 and what else is set on objects of the same shape."""
    if _compare_copies(findings, pair):
        _compare_scale(findings, pair)
        _compare_side(findings, pair)

    for row, now, made_for in (
        (Row.PAINTED_SUPPORTS, pair.now.painted_supports, pair.made_for.painted_supports),
        (Row.PAINTED_COLOURS, pair.now.painted_colours, pair.made_for.painted_colours),
        (Row.HEIGHT_PROFILE, pair.now.height_profile, pair.made_for.height_profile),
        (Row.OBJECT_SETTINGS, _as_text(pair.now), _as_text(pair.made_for)),
    ):
        if now is None or made_for is None:
            _note_missing(findings, row, now, made_for)
        elif now != made_for:
            findings.differences.append(Difference(row))


def _as_text(entry: PlateObject) -> str | None:
    if entry.settings is None:
        return None

    return json.dumps(dict(entry.settings), sort_keys=True) if entry.settings else NONE


def _compare_copies(findings: Findings, pair: _Pair) -> bool:
    if pair.now.copies == pair.made_for.copies:
        return True

    findings.differences.append(
        Difference(Row.COPIES, str(pair.now.copies), str(pair.made_for.copies))
    )

    return False


def is_same_scale(one: Placement, other: Placement) -> bool:
    if one.placed_shape is not None and one.placed_shape == other.placed_shape:
        return True

    # An unknown scale, such as that of typed figures, isn't compared.
    if one.scale is None or other.scale is None:
        return True

    return _is_near(one.scale, other.scale, _SCALE_TOLERANCE, is_share=True)


def is_same_side(one: Placement, other: Placement) -> bool:
    # The side an STL lies on isn't known, so it isn't compared.
    if one.down is None or other.down is None:
        return True

    return _is_near(one.down, other.down, _DOWN_TOLERANCE, is_share=False)


def _compare_scale(findings: Findings, pair: _Pair) -> None:
    if unmatched := _first_unmatched(pair, is_same_scale):
        now, made_for = unmatched
        findings.differences.append(
            Difference(Row.SCALE, _percent(now.scale), _percent(made_for.scale))
        )


def _compare_side(findings: Findings, pair: _Pair) -> None:
    if _first_unmatched(pair, is_same_side):
        findings.differences.append(Difference(Row.DIRECTION))


def _is_near(one: Vector, other: Vector, tolerance: Decimal, *, is_share: bool) -> bool:
    if is_share:
        return all(
            abs(first - second) <= tolerance * max(first, second)
            for first, second in zip(one, other, strict=True)
        )

    squares = sum(((a - b) ** 2 for a, b in zip(one, other, strict=True)), Decimal(0))

    return squares <= tolerance**2


def _first_unmatched(
    pair: _Pair, is_same: Callable[[Placement, Placement], bool]
) -> tuple[Placement, Placement] | None:
    """Two copies can lie differently, so each copy needs a partner on the other side."""
    others = pair.made_for.placements
    left = [one.copies for one in others]
    without_partner: list[Placement] = []

    for placement in pair.now.placements:
        copies = placement.copies

        for index, other in enumerate(others):
            if copies and left[index] and is_same(placement, other):
                taken = min(copies, left[index])
                copies -= taken
                left[index] -= taken

        if copies:
            without_partner.append(placement)

    rest = [other for index, other in enumerate(others) if left[index]]

    return (without_partner[0], rest[0]) if without_partner and rest else None


def _percent(scale: Vector | None) -> str | None:
    if scale is None:
        return None

    percents = [f"{(factor * 100).quantize(Decimal('0.01')).normalize():f}" for factor in scale]

    return percents[0] if len(set(percents)) == 1 else " x ".join(percents)


def _note_missing(findings: Findings, row: Row, now: object, made_for: object) -> None:
    if now:
        findings.missing_there.add(row)
    elif made_for:
        findings.missing_here.add(row)
    else:
        findings.missing_in_both.add(row)
