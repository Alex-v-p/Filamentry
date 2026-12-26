"""Room on the disk: asked before something is stored that takes real space."""

from enum import StrEnum

from filamentry.core.errors import ConflictError


class SpaceFor(StrEnum):
    # Files of the owner, reading folders, photos, camera pictures and the demo data.
    FILES = "files"
    # What can be made again. It stops earlier, so that the last space is left for files.
    PREVIEWS = "previews"


class DiskFullError(ConflictError):
    """A refusal like any other: nothing was stored, and the page shows ``detail``."""

    code = "disk_full"
    title = "The disk is full"

    def __init__(self) -> None:
        super().__init__("The disk is full. Free some space first.")


def require_space(purpose: SpaceFor = SpaceFor.FILES) -> None:
    """Raises ``DiskFullError`` when there is too little room left for this.

    Call it before anything is written. Background work catches the refusal and goes on without the
    picture or preview. Weighing, results, settings and clearing never ask.

    For now it lets everything through; the limits of docs/design/D9.md, "Disk", come with storage.
    """
