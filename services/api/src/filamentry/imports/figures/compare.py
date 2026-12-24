"""Compares a plate as it is now with the plate that figures were made for.

A difference is a value that is known on both sides and isn't the same. A value that is known on
one side only is never a difference, and never the same either.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

from filamentry.imports.figures.compare_objects import compare_objects
from filamentry.imports.figures.facts import PlateFacts, PlateFilament
from filamentry.imports.figures.findings import Difference, Findings, ShapeReading
from filamentry.imports.figures.rows import (
    FILAMENT_KEYS,
    FILAMENT_ROWS,
    HEIGHT_RANGES,
    ROW_OF_KEY,
    SETTING_KEYS,
    SHAPE_ROWS,
    Row,
    is_unused,
)


@dataclass(frozen=True)
class Comparison:
    differences: tuple[Difference, ...] = ()
    missing_here: tuple[Row, ...] = ()  # the plate, or its project, doesn't say it
    missing_there: tuple[Row, ...] = ()  # the file of the figures doesn't say it
    missing_in_both: tuple[Row, ...] = ()
    # Left out because another material is chosen.
    not_compared: tuple[Row, ...] = ()
    shape: ShapeReading = ShapeReading.READ
    # Two files, and neither names a single print setting.
    has_no_settings: bool = False
    is_same_content: bool = False
    has_project: bool = True

    @property
    def missing_on_one_side(self) -> tuple[Row, ...]:
        return tuple(sorted({*self.missing_here, *self.missing_there}))

    @property
    def is_same(self) -> bool:
        """Everything that is compared is the same, or missing on both sides."""
        return (
            not self.differences
            and not self.missing_on_one_side
            and self.shape is ShapeReading.READ
            and not self.has_no_settings
        )


@dataclass
class _Rows:
    """Collects what each row says; a row that differs isn't missing as well."""

    findings: Findings = field(default_factory=Findings)
    # Rows of which at least one value is known on both sides.
    compared: set[Row] = field(default_factory=set)

    def value(
        self,
        row: Row,
        now: str | None,
        made_for: str | None,
        key: str | None = None,
        *,
        is_detail: bool = False,
    ) -> None:
        """``is_detail``: a value of a setting that neither side names, such as the ironing speed
        without "ironing": it can differ, but doesn't make the row known."""
        if now is None and made_for is None:
            self.findings.missing_in_both.add(row)
        elif now is None:
            self.findings.missing_here.add(row)
        elif made_for is None:
            self.findings.missing_there.add(row)
        else:
            if not is_detail:
                self.compared.add(row)

            if now != made_for:
                self.findings.differences.append(Difference(row, now, made_for, key))

    def perhaps_used(self, row: Row, now: str | None, made_for: str | None) -> None:
        """Of a filament that neither plate surely uses. Another value may matter or not, so it is
        no difference, but nobody can say that the plates are the same."""
        if now != made_for:
            self.findings.missing_here.add(row)
            self.findings.missing_there.add(row)


def compare(
    now: PlateFacts,
    made_for: PlateFacts,
    *,
    holds_shape: bool = True,
    other_material: bool = False,
    are_two_files: bool = False,
) -> Comparison:
    """``holds_shape`` False: figures of a file without a shape, so its shape rows aren't listed.

    ``are_two_files``: each side is what another file says, so objects that they leave out aren't
    the same shape. A plate without any shape, for which figures were typed, stays the same.

    ``other_material``: the owner chose another material than that of the project.
    """
    # Exactly the same content needs no shape and no setting to be the same.
    if _is_same_content(now, made_for):
        return Comparison(
            missing_in_both=_named_by_neither(now),
            is_same_content=True,
            has_project=now.has_project,
        )

    rows = _Rows()
    shape = compare_objects(rows.findings, now, made_for, are_two_files=are_two_files)
    _compare_filaments(rows, now.filaments, made_for.filaments)
    _compare_settings(rows, now, made_for, holds_shape=holds_shape)
    # A row of several values is only named as missing when neither side says any of them.
    rows.findings.missing_in_both -= rows.compared

    return _result(rows.findings, now, made_for, shape, holds_shape, other_material)


def _is_same_content(now: PlateFacts, made_for: PlateFacts) -> bool:
    """The same file, unless "Read it again" found more in it than the figures were told."""
    if now.content is None or now.content != made_for.content:
        return False

    return now.settings.items() <= made_for.settings.items()


def _named_by_neither(plate: PlateFacts) -> tuple[Row, ...]:
    rows = _Rows()
    _compare_settings(rows, plate, plate)

    return tuple(sorted(rows.findings.missing_in_both - rows.compared))


def _compare_settings(
    rows: _Rows, now: PlateFacts, made_for: PlateFacts, *, holds_shape: bool = True
) -> None:
    several = max(_used(now.filaments), _used(made_for.filaments)) >= 2

    for entry in SETTING_KEYS:
        if entry.row is Row.PRIME_TOWER and not several:
            continue

        if is_unused(entry, now.settings) or is_unused(entry, made_for.settings):
            continue

        # Height ranges are drawn on an object, so a file without a shape can't name them.
        if entry.key == HEIGHT_RANGES and not holds_shape and entry.key not in made_for.settings:
            continue

        is_named = entry.switch in now.settings or entry.switch in made_for.settings
        rows.value(
            entry.row,
            now.settings.get(entry.key),
            made_for.settings.get(entry.key),
            entry.key,
            is_detail=(
                entry.switch is not None and ROW_OF_KEY[entry.switch] is entry.row and not is_named
            ),
        )


def _used(filaments: Sequence[PlateFilament] | None) -> int:
    return sum(one.is_used for one in filaments or ())


def _compare_filaments(
    rows: _Rows,
    now: Sequence[PlateFilament] | None,
    made_for: Sequence[PlateFilament] | None,
) -> None:
    pairs, extra_now, extra_made_for = pair_filaments(now or (), made_for or ())

    if not now or not made_for:
        for row in (Row.MATERIAL, Row.COLOUR, *FILAMENT_KEYS.values()):
            rows.value(row, None if not now else "", None if not made_for else "")

        return

    for one, other in pairs:
        if not one.is_used and not other.is_used:
            rows.perhaps_used(Row.MATERIAL, _folded(one.material), _folded(other.material))
            rows.perhaps_used(Row.COLOUR, _folded(one.colour), _folded(other.colour))

            for key, row in FILAMENT_KEYS.items():
                rows.perhaps_used(row, one.settings.get(key), other.settings.get(key))

            continue

        rows.value(Row.MATERIAL, _folded(one.material), _folded(other.material))
        rows.value(Row.COLOUR, _folded(one.colour), _folded(other.colour))

        for key, row in FILAMENT_KEYS.items():
            rows.value(row, one.settings.get(key), other.settings.get(key), key)

    for filament in extra_now:
        rows.findings.differences.append(Difference(Row.MATERIAL, _description(filament), None))

    for filament in extra_made_for:
        rows.findings.differences.append(Difference(Row.MATERIAL, None, _description(filament)))


def pair_filaments(
    now: Sequence[PlateFilament], made_for: Sequence[PlateFilament]
) -> tuple[list[tuple[PlateFilament, PlateFilament]], list[PlateFilament], list[PlateFilament]]:
    """Pairs what is most alike. The slot isn't compared, so the number only breaks a tie.

    What is left over is only returned when its plate surely uses it.
    """
    left = list(now)
    right = list(made_for)
    pairs = []

    for is_alike in (_is_equal, _has_same_material, _has_same_channel, _is_anything):
        for one in list(left):
            fitting = [other for other in right if is_alike(one, other)]

            if not fitting or (is_alike is _is_anything and not one.is_used):
                continue

            fitting.sort(key=lambda other: (other.channel != one.channel, not other.is_used))
            pairs.append((one, fitting[0]))
            left.remove(one)
            right.remove(fitting[0])

    return pairs, [one for one in left if one.is_used], [one for one in right if one.is_used]


def _is_equal(one: PlateFilament, other: PlateFilament) -> bool:
    return (_folded(one.material), _folded(one.colour)) == (
        _folded(other.material),
        _folded(other.colour),
    )


def _has_same_material(one: PlateFilament, other: PlateFilament) -> bool:
    return one.material is not None and _folded(one.material) == _folded(other.material)


def _has_same_channel(one: PlateFilament, other: PlateFilament) -> bool:
    return one.channel is not None and one.channel == other.channel


def _is_anything(one: PlateFilament, other: PlateFilament) -> bool:
    return other.is_used


def _folded(value: str | None) -> str | None:
    return None if value is None else value.casefold()


def _description(filament: PlateFilament) -> str:
    return " ".join(part for part in (filament.colour, filament.material) if part)


def _result(
    findings: Findings,
    now: PlateFacts,
    made_for: PlateFacts,
    shape: ShapeReading,
    holds_shape: bool,
    other_material: bool,
) -> Comparison:
    ignored = FILAMENT_ROWS if other_material else frozenset[Row]()

    def left(rows: set[Row]) -> set[Row]:
        differing = {one.row for one in findings.differences}

        return rows - ignored - differing

    missing_here = left(findings.missing_here)
    missing_there = left(findings.missing_there)
    missing_in_both = left(findings.missing_in_both)

    if not now.has_project:
        # There is nothing to hold the settings against, so only what is known counts.
        missing_here.clear()
        missing_in_both -= set(Row) - SHAPE_ROWS

    if not holds_shape:
        missing_here -= SHAPE_ROWS
        missing_there -= SHAPE_ROWS
        missing_in_both -= SHAPE_ROWS

    # A row of several values can miss one here and another there.
    missing_in_both -= missing_here | missing_there

    return Comparison(
        differences=tuple(
            sorted(
                (one for one in findings.differences if one.row not in ignored),
                key=lambda one: one.row,
            )
        ),
        missing_here=tuple(sorted(missing_here)),
        missing_there=tuple(sorted(missing_there)),
        missing_in_both=tuple(sorted(missing_in_both)),
        not_compared=tuple(sorted(ignored)),
        shape=shape if holds_shape else ShapeReading.READ,
        has_no_settings=(
            holds_shape and now.has_project and not now.settings and not made_for.settings
        ),
        has_project=now.has_project,
    )
