"""Which filaments of a plate have no line in a set of figures."""

from collections.abc import Callable, Sequence

from filamentry.imports.figures.facts import Line, PlateFilament

type _IsLine = Callable[[PlateFilament, Line], bool]


def filaments_left_out(
    filaments: Sequence[PlateFilament], lines: Sequence[Line]
) -> list[PlateFilament]:
    """The filaments that the plate surely uses and that no line is about.

    A line is about the filament with its material and colour, else about the one in its slot. Names
    can be written in another way, so any line that is left can still be about any filament.
    """
    without_line = [one for one in filaments if one.is_used]

    # The total alone says enough about a single filament.
    if not lines and len(without_line) < 2:
        return []

    left = list(lines)
    ways: tuple[_IsLine, ...] = (_has_names_and_slot, _has_names, _has_slot, _is_any)

    for is_about in ways:
        for filament in list(without_line):
            line = next((one for one in left if is_about(filament, one)), None)

            if line is not None:
                left.remove(line)
                without_line.remove(filament)

    return without_line


def _has_names_and_slot(filament: PlateFilament, line: Line) -> bool:
    return _has_names(filament, line) and _has_slot(filament, line)


def _has_names(filament: PlateFilament, line: Line) -> bool:
    return _names(filament.material, filament.colour) == _names(line.material, line.colour)


def _names(material: str | None, colour: str | None) -> tuple[str, str]:
    return (material or "").casefold(), (colour or "").casefold()


def _has_slot(filament: PlateFilament, line: Line) -> bool:
    return filament.channel == line.channel


def _is_any(filament: PlateFilament, line: Line) -> bool:
    return True
