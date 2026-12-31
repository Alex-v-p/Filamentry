"""The stored first look: loading it, what it holds, and letting go of its copies."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports import stored_bytes
from filamentry.imports.folders.facts import LookChoices, LookFacts
from filamentry.imports.folders.models import FirstLook
from filamentry.imports.models import WatchedFile
from filamentry.imports.watched_scope import is_in
from filamentry.library import service as library

# What ``library.hold_file`` calls the holds of the copies, by the ID of the watched file.
HOLDER = "first_look"


def load(session: Session, folder_id: UUID, *, lock: bool = False) -> FirstLook | None:
    """Lock the folder first, when both are needed."""
    of_folder = select(FirstLook).where(FirstLook.folder_id == folder_id)

    if lock:
        of_folder = of_folder.with_for_update().execution_options(populate_existing=True)

    return session.scalars(of_folder).first()


def facts_in(look: FirstLook) -> LookFacts:
    return LookFacts.model_validate(look.groups)


def choices_in(look: FirstLook) -> LookChoices:
    return LookChoices.model_validate(look.choices)


def save_facts(look: FirstLook, facts: LookFacts) -> None:
    look.groups = facts.model_dump(mode="json")


def save_choices(look: FirstLook, choices: LookChoices) -> None:
    look.choices = choices.model_dump(mode="json")


def row_at(session: Session, folder_id: UUID, path: str) -> WatchedFile | None:
    return session.scalars(
        select(WatchedFile).where(
            is_in(folder_id), WatchedFile.path == path, ~WatchedFile.is_displaced
        )
    ).first()


def release_copies(session: Session, rows: list[WatchedFile]) -> None:
    """The copies go, unless something else uses the same bytes."""
    stored = [row.stored_file_id for row in rows if row.stored_file_id is not None]

    for row in rows:
        library.release_file(session, HOLDER, row.id)

    stored_bytes.remove_unused(session, stored)


def take_back_copies(session: Session, rows: list[WatchedFile]) -> None:
    """As ``release_copies``, for files that will be read again or not at all."""
    release_copies(session, rows)

    for row in rows:
        row.stored_file_id = None
        row.sha256 = None
        row.model_id = None
