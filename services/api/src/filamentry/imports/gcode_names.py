"""Names: what OrcaSlicer's file names say, how a name is guessed, and when two names are one."""

import re
from collections.abc import Collection

from filamentry.core.text import visible_text
from filamentry.imports.parsing.types import ImportKind, ParsedFile
from filamentry.imports.values import file_stem

# OrcaSlicer's own pattern: ECC2_{nozzle}_{model}_{filament}_{layer height}_{time}.gcode
_FRONT = re.compile(r"^ECC2_\d+(?:\.\d+)?_", re.IGNORECASE)
_TIME = re.compile(r"_(?=\d)(?:\d+d)?(?:\d+h)?(?:\d+m)?(?:\d+s)?$", re.IGNORECASE)
_LAYER_HEIGHT = re.compile(r"_\d+(?:\.\d+)?$")

_PLATE_NUMBER = re.compile(r"plate[ _-]?(\d+)", re.IGNORECASE)
_MARKS = re.compile(
    r"\(\d+\)|\bv\d+(?:\.\d+)*\b|\br\d+\b|\b\d{4}[ .-]\d{2}[ .-]\d{2}\b|\b\d{8}\b", re.IGNORECASE
)
_WORD = re.compile(r"[^\W_]+")


def model_in_name(file_name: str, materials: Collection[str] = ()) -> str | None:
    """``{model}`` of OrcaSlicer's pattern. None: the name doesn't follow it.

    ``materials``: the filament names in the notes of the file, which may hold spaces and "_".
    """
    stem = file_stem(file_name)
    front = _FRONT.match(stem)

    if front is None:
        return None

    rest = stem[front.end() :]

    for ending in (_TIME, _LAYER_HEIGHT):
        found = ending.search(rest)

        if found is None or found.start() == 0:
            return None

        rest = rest[: found.start()]

    for material in sorted(materials, key=len, reverse=True):
        if rest.lower().endswith(f"_{material.lower()}"):
            return rest[: -len(material) - 1] or None

    return None


def materials_of(parsed: ParsedFile) -> set[str]:
    return {one.material for plate in parsed.plates for one in plate.channels if one.material}


def is_gcode(parsed: ParsedFile) -> bool:
    return parsed.kind is ImportKind.GCODE


def base_name(file_name: str, parsed: ParsedFile | None) -> str:
    """The part of the file name that names the design."""
    if parsed is not None and is_gcode(parsed):
        return model_in_name(file_name, materials_of(parsed)) or file_stem(file_name)

    return file_stem(file_name)


def guessed_name(file_name: str, parsed: ParsedFile | None) -> str:
    """The title in the file, else its name with spaces and a capital first letter."""
    title = visible_text(parsed.metadata.get("title")) if parsed else None

    if title:
        return title[:120]

    spaced = " ".join(re.sub(r"[-_]+", " ", base_name(file_name, parsed)).split())
    name = visible_text(spaced) or file_name

    return (name[:1].upper() + name[1:])[:120]


def words(name: str) -> set[str]:
    return set(_WORD.findall(name.casefold()))


def comparable(name: str) -> str:
    """ "The same name": without the ending, version, "(1)" and date, capitals, "-" and "_"."""
    spaced = re.sub(r"[-_]+", " ", file_stem(name)).casefold()

    return " ".join(_MARKS.sub(" ", spaced).split())


def is_named_in(name: str, text: str) -> bool:
    """Whether every word of the name is in the text."""
    wanted = words(name)

    return bool(wanted) and wanted <= words(text)


def plate_number_in(file_name: str) -> str | None:
    """Only right after the word "plate": any other number can be a size or a version."""
    found = _PLATE_NUMBER.search(file_name)

    return found[1] if found else None
