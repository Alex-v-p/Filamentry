"""What the first look keeps: what each file is, and what the owner chose so far."""

from collections.abc import Iterable
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel

from filamentry.imports.filled_in import DEFAULT_COLLECTION
from filamentry.imports.folders.schemas import FileInGroupRole
from filamentry.imports.gcode_names import materials_of
from filamentry.imports.grouping import group_objects
from filamentry.imports.objects import file_objects
from filamentry.imports.parsing.types import FileContainer, ParsedFile

_MAX_NAMES = 200


class FileKind(StrEnum):
    SHAPE = "shape"  # an STL
    PROJECT = "project"
    SLICED = "sliced"  # grams and time
    SIDE = "side"  # a photo, a note or a CAD file
    NOT_READ = "not_read"


class FileFacts(BaseModel):
    size_bytes: int
    kind: FileKind
    parts: int = 0
    plates: int = 0
    shapes: list[str] = []
    title: str | None = None
    materials: list[str] = []
    same_as: str | None = None  # the first file of this look with these bytes
    is_known: bool = False  # the app has these bytes
    looks_known: bool = False  # a model has this shape


class LookFacts(BaseModel):
    files: dict[str, FileFacts] = {}
    # What is there and can't be read. Kept after the first look too, for the last check.
    unreadable: list[str] = []
    unreadable_count: int = 0

    def add_unreadable(self, paths: Iterable[str]) -> None:
        for path in paths:
            self.unreadable_count += 1

            if len(self.unreadable) < _MAX_NAMES:
                self.unreadable.append(path)


def facts_of(size_bytes: int, path: str, parsed: ParsedFile) -> FileFacts:
    groups = group_objects(file_objects(parsed, path))
    shapes = [one.fingerprint for one in groups if one.fingerprint]

    if parsed.container in (FileContainer.GCODE, FileContainer.SLICED_3MF):
        kind = FileKind.SLICED
    elif parsed.geometry is None:
        # Too detailed, or without a shape: what it holds can't be said.
        kind = FileKind.NOT_READ
    else:
        kind = FileKind.SHAPE if parsed.container is FileContainer.STL else FileKind.PROJECT

    return FileFacts(
        size_bytes=size_bytes,
        kind=kind,
        parts=len(groups),
        plates=len(parsed.plates),
        shapes=shapes,
        title=parsed.metadata.get("title"),
        materials=sorted(materials_of(parsed)),
    )


# --- The choices ----------------------------------------------------------------------------------


class FileChoice(BaseModel):
    role: FileInGroupRole
    part_name: str | None = None
    revision_number: int | None = None


class GroupChoice(BaseModel):
    is_ticked: bool | None = None
    name: str | None = None
    join_with: str | None = None


# --- "Add 9 models" -------------------------------------------------------------------------------


class StepKind(StrEnum):
    NEW_MODEL = "new_model"
    REVISION = "revision"  # the next one of its only part
    SAME_SHAPE = "same_shape"  # the shape is in the project already
    ALONG = "along"  # kept with the model, and nothing on its plates changes


class Step(BaseModel):
    """One import. The steps of a group are added in their order."""

    path: str
    kind: StepKind = StepKind.NEW_MODEL
    goes_with: list[str] = []
    use_now: bool = True
    import_id: UUID | None = None
    is_done: bool = False


class GroupToAdd(BaseModel):
    name: str
    steps: list[Step]
    model_id: UUID | None = None
    # A step asks something, or was refused: that import and the later ones wait for the owner.
    is_stopped: bool = False


class FileThatWaits(BaseModel):
    """A file with what the owner said about it, or else what the app thinks that it is."""

    path: str
    role: FileInGroupRole
    part_name: str | None = None
    revision_number: int | None = None
    is_chosen: bool = False
    goes_with: str | None = None  # the file of this group whose import it joins
    import_id: UUID | None = None


class GroupThatWaits(BaseModel):
    """Its files, the one that others join first.

    ASSUMPTION(one-import-per-group): an import holds one file with shapes. So a group with several
    becomes several imports, and this keeps the answers and that they belong together.
    """

    group_name: str
    name: str | None  # only when the owner typed it
    files: list[FileThatWaits]

    @property
    def paths(self) -> list[str]:
        return [one.path for one in self.files]


class AddPlan(BaseModel):
    to_add: list[GroupToAdd] = []
    waiting: list[GroupThatWaits] = []
    # Groups of a folder inside this one, which have their imports already.
    taken_over: list[GroupThatWaits] = []
    left_out: dict[str, str] = {}  # path to a ``LeftOutReason``
    copies: list[str] = []  # the same bytes as another file of the look
    is_prepared: bool = False


class LookChoices(BaseModel):
    collection: str | None = DEFAULT_COLLECTION
    groups: dict[str, GroupChoice] = {}
    files: dict[str, FileChoice] = {}
    # "Replace": the places of the watched folders inside this one. They stay as they are until
    # "Add" or "Not now", so that "Cancel" takes nothing away.
    replaces: list[str] = []
    plan: AddPlan | None = None
