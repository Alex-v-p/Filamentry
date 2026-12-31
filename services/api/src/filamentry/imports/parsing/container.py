"""What kind of file it is, which decides whether it can be the project of a plate.

ASSUMPTION(orca-sliced-content): a 3MF is a sliced file (.gcode.3mf) when at least one plate file in
it holds a command. Nobody has checked this with a real project that was saved after slicing.
"""

import re

from filamentry.imports.parsing.types import FileContainer

# Any file ending in .gcode inside Metadata/, whatever its capitals.
_PLATE_FILE = re.compile(r"metadata/.+\.gcode", re.IGNORECASE)
_SLICED_NAME = re.compile(r"\.gcode(\s*\(\d+\))?\.3mf(\s*\(\d+\))?$", re.IGNORECASE)


def is_plate_file(name: str) -> bool:
    return _PLATE_FILE.fullmatch(name) is not None


def container_of_3mf(file_name: str, *, has_sliced_plate: bool) -> FileContainer:
    """By its content first, and only without a sliced plate by its name."""
    if has_sliced_plate or _SLICED_NAME.search(file_name.strip()):
        return FileContainer.SLICED_3MF

    return FileContainer.PROJECT_3MF
