"""The history entry about the files that the owner accepted in one step.

The models are made one by one while a scan copies the files, and a file that the app already had
makes none. So the entry is written once every accepted file is dealt with. Until then
``WatchedFile.group_key`` holds the acceptance and the group of a file, and ``added_model_id`` the
model that was made when the file was copied.
"""

from collections.abc import Collection, Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER, LinkedItem
from filamentry.core.ids import new_id
from filamentry.imports import history, history_text, undo_values
from filamentry.imports.models import WatchedFile
from filamentry.imports.watched_states import FileState, file_name_of
from filamentry.library import service as library

# ASSUMPTION(one-folder): the only watched folder has no ID of its own yet. In the history it goes
# by this one, which the first folder has to get once there can be several.
WATCHED_FOLDER_ID = UUID("019b76da-a800-7000-8000-000000000001")


def group_key(acceptance_id: UUID, number: int) -> str:
    return f"{acceptance_id}:{number}"


def _acceptance_of(key: str) -> str:
    return key.partition(":")[0]


def record_added_models(session: Session, folder_name: str, unreadable: Collection[str]) -> None:
    """Writes "Added 3 models" for every acceptance that is complete, or "Added {model}" for one.

    A file that can't be read (``unreadable``) doesn't hold up the entry about the others. When it
    can be read later, its model has an entry of its own.
    """
    session.flush()
    waiting: dict[str, list[WatchedFile]] = {}

    for row in session.scalars(
        select(WatchedFile).where(WatchedFile.group_key.is_not(None)).order_by(WatchedFile.path)
    ):
        waiting.setdefault(_acceptance_of(row.group_key or ""), []).append(row)

    for acceptance_id, rows in waiting.items():
        if any(row.state == FileState.ACCEPTED and row.path not in unreadable for row in rows):
            continue

        has_entry = _record(session, folder_name, acceptance_id, rows)
        _let_go(rows, has_entry=has_entry)


def _let_go(rows: Sequence[WatchedFile], *, has_entry: bool) -> None:
    """The entry is written. A file that was skipped still needs its group when it can be copied."""
    later_keys: dict[str, str] = {}

    for row in rows:
        row.added_model_id = None

        if row.sha256 is not None:
            row.group_key = None
        elif has_entry and row.group_key is not None:
            # Too late for that entry, so what comes of its group is recorded by itself.
            row.group_key = later_keys.setdefault(row.group_key, group_key(new_id(), 1))


def _record(
    session: Session, folder_name: str, acceptance_id: str, rows: Sequence[WatchedFile]
) -> bool:
    """False when no model was added, so there is nothing to say."""
    added = {row.added_model_id: row for row in rows if row.added_model_id is not None}

    if not added:
        return False

    if len(added) == 1:
        [(model_id, row)] = added.items()
        library.record_model_added(session, OWNER, model_id, file_name_of(row))

        return True

    models = [
        library.added_model_item(session, OWNER, model_id, file_name_of(row))
        for model_id, row in added.items()
    ]
    words = history_text.models_added(models)
    history.log(
        session,
        OWNER,
        "folder.accepted",
        words.sentence,
        words.detail,
        target_type="library",
        items=[*words.items, LinkedItem("folder", WATCHED_FOLDER_ID, folder_name)],
        facts={"files": len(rows)},
        changed_values=[undo_values.folder_models(acceptance_id)],
        can_undo=True,
        dedupe_key=f"imports:folder.accepted:{acceptance_id}",
    )

    return True
