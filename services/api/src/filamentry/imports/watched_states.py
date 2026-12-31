"""What a file of the watched folder is to Filamentry."""

from enum import StrEnum
from pathlib import PurePosixPath

from filamentry.imports.models import WatchedFile

# Missing only after it was gone in two scans in a row, so a rename in progress is not reported.
ABSENT_SCANS_BEFORE_MISSING = 2


class FileState(StrEnum):
    OBSERVED = "observed"  # waiting to stay unchanged
    PROPOSED = "proposed"  # in the first preview
    PROPOSED_CHANGED = "proposed_changed"  # saved again since; waiting to stay unchanged
    ACCEPTED = "accepted"  # chosen in the preview, about to be copied
    IMPORTED = "imported"
    DUPLICATE = "duplicate"  # same content as a file the app already has
    SKIPPED = "skipped"
    LEFT_OUT = "left_out"  # its content isn't offered again, see ``folders/left_out.py``
    FORGOTTEN = "forgotten"  # it was missing, and the owner said to stop looking


# In these states ``sha256`` is what the file in the folder holds, not an earlier save.
CURRENT_CONTENT = (FileState.IMPORTED, FileState.DUPLICATE)


def file_name_of(row: WatchedFile) -> str:
    return PurePosixPath(row.path).name
