"""What the pages about watched folders send and get. Every path is inside the location that was
set at installation, never an absolute one."""

from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.core.pagination import Page
from filamentry.core.quantities import UtcInstant
from filamentry.core.text import StorableText, VisibleName

FolderPath = Annotated[StorableText, Field(min_length=1, max_length=4000)]
FolderName = Annotated[VisibleName, Field(max_length=120)]
CollectionName = Annotated[VisibleName, Field(max_length=60)]


class CheckInterval(StrEnum):
    TEN_MINUTES = "10m"
    THIRTY_MINUTES = "30m"
    HOUR = "1h"
    DAY = "1d"  # at 03:00


class FolderState(StrEnum):
    """What the list of folders shows."""

    FIRST_LOOK = "first_look"  # its files are being read, or its first look waits
    AVAILABLE = "available"
    CHECKING = "checking"
    PAUSED = "paused"
    OFFLINE = "offline"
    EMPTY = "empty"  # while files were known
    OTHER_DISK = "other_disk"
    PART_OFFLINE = "part_offline"
    PART_OTHER_DISK = "part_other_disk"


class FirstLookState(StrEnum):
    READING = "reading"
    WAITING = "waiting"  # read, and waits for the owner's choices
    ADDING = "adding"
    DONE = "done"


class LeftOutReason(StrEnum):
    LEFT_OUT = "left_out"
    UNTICKED = "unticked"
    DISCARDED = "discarded"
    CANCELLED = "cancelled"
    FORGOTTEN = "forgotten"
    IGNORED = "ignored"
    WAITED_90_DAYS = "waited_90_days"
    TURNED_DOWN = "turned_down"
    TOO_BIG = "too_big"


class FileInGroupRole(StrEnum):
    """ "What are these files?" (B92)."""

    PART = "part"
    REVISION = "revision"
    REVISION_IN_USE = "revision_in_use"
    PLATES = "plates"
    FIGURES = "figures"
    GOES_ALONG = "goes_along"
    SEPARATE = "separate"
    LEAVE_OUT = "leave_out"


class GroupStanding(StrEnum):
    READY = "ready"
    NEEDS_YOU = "needs_you"
    LEFT_OUT = "left_out"
    ALREADY_HERE = "already_here"
    UNSURE = "unsure"  # files without a shared name


class TreeEntryOut(BaseModel):
    """A subfolder in the picker."""

    path: str
    name: str
    readable_files: int | None  # null: not counted, never "no files"
    has_subfolders: bool
    is_watched: bool


class FolderTreeOut(BaseModel):
    has_location: bool  # false: no location was set at installation
    entries: list[TreeEntryOut]


class NewFolderIn(BaseModel):
    path: FolderPath
    interval: CheckInterval = CheckInterval.TEN_MINUTES
    # A folder around one that is watched already: take its place, or skip it.
    inner_folders: Literal["replace", "keep_both"] = "keep_both"
    include_root: bool = False
    automatic: bool = False


class ChangeFolderIn(BaseModel):
    """A field that isn't sent stays as it is."""

    version: int
    name: FolderName | None = None
    interval: CheckInterval | None = None
    collection: CollectionName | None = None
    is_paused: bool | None = None


class FolderQuestionOut(BaseModel):
    """About the folder itself, or about a share inside it."""

    id: UUID
    kind: Literal["other_disk", "empty", "gone", "unreachable"]
    subfolder: str | None
    last_good_check_at: UtcInstant | None


class FolderAnswerIn(BaseModel):
    question_id: UUID
    answer: Literal["use_this_disk", "really_empty", "gone_for_good"]


class FolderOut(BaseModel):
    id: UUID
    version: int
    path: str
    name: str
    interval: CheckInterval
    collection: str | None
    state: FolderState
    is_paused: bool
    is_demo: bool
    questions: list[FolderQuestionOut]
    first_look: FirstLookState | None
    models: int
    new_files: int
    missing_files: int
    left_out_files: int
    other_files: int
    skipped_links: list[str]
    # What the last look at the folder found and couldn't read: the first names, a folder with a "/"
    # at the end, and how many there are.
    unreadable: list[str]
    unreadable_count: int
    last_good_check_at: UtcInstant | None
    next_check_at: UtcInstant | None
    # While a check runs. Null: none does, or the number isn't known yet.
    files_checked: int | None
    files_to_check: int | None


class FirstLookAnswerOut(BaseModel):
    """What the owner said about a file in "What are these files?"."""

    group: str  # files with the same group belong together
    role: FileInGroupRole
    part_name: str | None
    revision_number: int | None


class FolderFileOut(BaseModel):
    id: UUID
    path: str
    file_name: str
    model_id: UUID | None
    import_id: UUID | None
    seen_at: UtcInstant
    first_look: FirstLookAnswerOut | None = None


class LeftOutOut(BaseModel):
    id: UUID
    path: str
    file_name: str
    reason: LeftOutReason
    is_gone: bool  # it can't be brought back
    left_out_at: UtcInstant


class FileInGroupOut(BaseModel):
    path: str
    file_name: str
    size_bytes: int
    role: FileInGroupRole
    roles: list[FileInGroupRole]  # those that fit this file
    part_name: str | None
    revision_number: int | None
    same_as: str | None  # the first file in the folder with these bytes


class FirstLookGroupOut(BaseModel):
    key: str
    name: str
    standing: GroupStanding
    reasons: list[str]
    is_ticked: bool
    files: list[FileInGroupOut]


class FirstLookOut(BaseModel):
    folder_id: UUID
    version: int
    state: FirstLookState
    files_read: int
    files_total: int | None  # null: still counting
    other_files: int
    # As in ``FolderOut``. The files count in ``files_total`` and not in ``files_read``.
    unreadable: list[str]
    unreadable_count: int
    collection: str | None
    ready_to_add: int  # models that "Add" makes now
    # "Adding 9 models, 4 done", and what the message at its end says.
    models_to_add: int
    models_added: int
    models_waiting: int  # they need the owner, in "All imports"
    files_left_out: int
    groups: Page[FirstLookGroupOut]


class FileRoleChoiceIn(BaseModel):
    path: FolderPath
    role: FileInGroupRole
    part_name: FolderName | None = None
    revision_number: Annotated[int, Field(ge=1, le=10_000)] | None = None


class GroupChoiceIn(BaseModel):
    key: str
    is_ticked: bool | None = None
    name: FolderName | None = None
    join_with: str | None = None
    files: list[FileRoleChoiceIn] | None = None


class FirstLookChoicesIn(BaseModel):
    version: int
    collection: CollectionName | None = None
    groups: Annotated[list[GroupChoiceIn], Field(max_length=2000)] = []


class FirstLookAddIn(BaseModel):
    """ "Add 9 models", or "Not now" when there are no groups. Checks start then."""

    version: int
    groups: Annotated[list[str], Field(max_length=2000)] = []


class MissingFolderFileOut(BaseModel):
    id: UUID
    path: str
    file_name: str
    model_id: UUID | None
    missing_since: UtcInstant
    # Where the same content is now. One: "Use new place". Several: only "Find it".
    places: list[str]


class FolderFilePlaceOut(BaseModel):
    """A row of "Find it": a file of the same kind that no other file needs."""

    path: str
    file_name: str
    has_same_content: bool


class NewPlaceIn(BaseModel):
    path: FolderPath
