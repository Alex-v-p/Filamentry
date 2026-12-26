"""What the routes and the worker ask of the watched folders.

The signatures are the contract with the web app. ``imports/watched*.py`` still watches the one
folder of the installation until these work.
"""

from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import Actor
from filamentry.core.pagination import Page
from filamentry.imports.folders.schemas import (
    ChangeFolderIn,
    FirstLookAddIn,
    FirstLookChoicesIn,
    FirstLookOut,
    FolderAnswerIn,
    FolderFileOut,
    FolderOut,
    FolderTreeOut,
    GroupStanding,
    LeftOutOut,
    NewFolderIn,
)


def folder_tree(session: Session, under: str | None) -> FolderTreeOut:
    raise NotImplementedError


def list_folders(session: Session) -> list[FolderOut]:
    """Those out of reach first, then by name."""
    raise NotImplementedError


def get_folder(session: Session, folder_id: UUID) -> FolderOut:
    raise NotImplementedError


def watch(session: Session, actor: Actor, new: NewFolderIn) -> UUID:
    """Starts the first look. Nothing is added before the owner says so."""
    raise NotImplementedError


def change(session: Session, actor: Actor, folder_id: UUID, changes: ChangeFolderIn) -> None:
    raise NotImplementedError


def unwatch(session: Session, actor: Actor, folder_id: UUID) -> None:
    """Models and open imports stay; the list of what was left out goes."""
    raise NotImplementedError


def request_check(session: Session, folder_id: UUID | None) -> None:
    """None: every folder."""
    raise NotImplementedError


def end_check(session: Session, folder_id: UUID) -> None:
    raise NotImplementedError


def answer(session: Session, actor: Actor, folder_id: UUID, given: FolderAnswerIn) -> None:
    raise NotImplementedError


def new_files(session: Session, folder_id: UUID, *, limit: int, offset: int) -> Page[FolderFileOut]:
    raise NotImplementedError


def known_files(
    session: Session, folder_id: UUID, *, limit: int, offset: int
) -> Page[FolderFileOut]:
    raise NotImplementedError


def left_out(session: Session, folder_id: UUID, *, limit: int, offset: int) -> Page[LeftOutOut]:
    raise NotImplementedError


def bring_back(session: Session, actor: Actor, folder_id: UUID, left_out_id: UUID) -> None:
    raise NotImplementedError


def set_place(session: Session, actor: Actor, folder_id: UUID, file_id: UUID, path: str) -> None:
    """Where a missing file is now ("Use new place", "Find it")."""
    raise NotImplementedError


def first_look(
    session: Session,
    folder_id: UUID,
    *,
    standing: GroupStanding | None,
    text: str | None,
    limit: int,
    offset: int,
) -> FirstLookOut:
    raise NotImplementedError


def choose_in_first_look(session: Session, folder_id: UUID, choices: FirstLookChoicesIn) -> None:
    raise NotImplementedError


def add_from_first_look(
    session: Session, actor: Actor, folder_id: UUID, choice: FirstLookAddIn
) -> None:
    raise NotImplementedError


def drop_first_look(session: Session, actor: Actor, folder_id: UUID) -> None:
    """While files are still read: the folder isn't watched after all."""
    raise NotImplementedError


def check_due_folders(factory: sessionmaker[Session]) -> None:
    """The loop of the worker. There are no folders of this kind until ``watch`` works."""
