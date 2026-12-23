"""The history entry about the files that the owner accepted in one step.

The models are made one by one while a scan copies the files, and a file that the app already had
makes none. So the entry is written once every accepted file is dealt with. Until then
``WatchedFile.group_key`` holds the acceptance and the group of a file.
"""

from collections.abc import Collection, Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER, LinkedItem
from filamentry.imports import history, history_text, undo_values
from filamentry.imports.models import WatchedFile
from filamentry.imports.watched_files import FileState

# ASSUMPTION(one-folder): the only watched folder has no ID of its own yet. In the history it goes
# by this one, which the first folder has to get once there can be several.
WATCHED_FOLDER_ID = UUID("019b76da-a800-7000-8000-000000000001")


def group_key(acceptance_id: UUID, number: int) -> str:
    return f"{acceptance_id}:{number}"


def _acceptance_of(key: str) -> str:
    return key.partition(":")[0]


def record_added_models(session: Session, folder_name: str, unreadable: Collection[str]) -> None:
    """Writes "Added 3 models" for every acceptance that is complete.

    A file that can't be read (``unreadable``) doesn't hold up the entry about the others. When it
    can be read later, its model has the library's own entry.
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

        _record(session, folder_name, acceptance_id, rows)

        # A file that was skipped still needs its group when it can be copied after all.
        for row in rows:
            if row.sha256 is not None:
                row.group_key = None


def _record(
    session: Session, folder_name: str, acceptance_id: str, rows: Sequence[WatchedFile]
) -> None:
    # A file that the app already had names the model it was in, which is not a new one.
    model_ids = dict.fromkeys(
        row.model_id for row in rows if row.model_id and row.state != FileState.DUPLICATE
    )
    models = [history.model_item(session, model_id) for model_id in model_ids]

    # "Added {model}" of the library says it all for a single one.
    if len(models) < 2:
        return

    words = history_text.models_added(OWNER, models)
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
