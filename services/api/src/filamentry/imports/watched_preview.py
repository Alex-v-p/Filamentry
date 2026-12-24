"""The first scan's proposal: one model per group of files, accepted at once or adjusted."""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import InvalidInputError
from filamentry.core.ids import new_id
from filamentry.core.jobs import enqueue
from filamentry.core.text import visible_text
from filamentry.imports import history, history_text, watched, watched_acceptance
from filamentry.imports.models import WatchedFile
from filamentry.imports.values import file_stem, normalised_name
from filamentry.imports.watched_disk import FolderState, set_state
from filamentry.imports.watched_states import FileState

SCAN_JOB = "imports.scan"


@dataclass(frozen=True)
class Group:
    name: str
    paths: tuple[str, ...]


def request_scan(session: Session) -> None:
    enqueue(session, SCAN_JOB, {}, dedupe_key=SCAN_JOB)


def proposed_groups(session: Session) -> list[Group]:
    """Files of one folder with the same name stem make one model."""
    paths = session.scalars(
        select(WatchedFile.path)
        .where(WatchedFile.state == FileState.PROPOSED)
        .order_by(WatchedFile.path)
    )
    names: dict[tuple[str, str], str] = {}
    members: dict[tuple[str, str], list[str]] = {}

    for path in paths:
        stem = file_stem(path)
        key = (str(PurePosixPath(path).parent), normalised_name(path) or stem)
        names.setdefault(key, stem)
        members.setdefault(key, []).append(path)

    return [Group(names[key], tuple(group)) for key, group in members.items()]


def accept_preview(session: Session, groups: Sequence[Group] | None = None) -> int:
    """Accepts the proposal, or the adjusted groups. Files left out stay proposed.

    Returns the number of files that will be imported. The copying is done by a scan job,
    which also writes the entry in the history, once it is known which models were added.
    """
    folder = watched.lock_folder(session)
    chosen = proposed_groups(session) if groups is None else list(groups)
    paths = [path for group in chosen for path in group.paths]

    if len(paths) != len(set(paths)) or any(visible_text(group.name) is None for group in chosen):
        raise InvalidInputError("Every group needs a name, and a file belongs to one group.")

    rows = {
        row.path: row
        for row in session.scalars(select(WatchedFile).where(WatchedFile.path.in_(paths)))
    }
    accepted = 0
    acceptance_id = new_id()

    for number, group in enumerate(chosen, start=1):
        group_key = watched_acceptance.group_key(acceptance_id, number)

        for path in group.paths:
            row = rows.get(path)

            # Already accepted, gone or never proposed: a repeat changes nothing.
            if row is None or row.state != FileState.PROPOSED:
                continue

            row.state = FileState.ACCEPTED
            row.group_key = group_key
            row.group_name = group.name.strip()
            accepted += 1

    if accepted:
        folder.preview_accepted_at = folder.preview_accepted_at or utc_now()
        request_scan(session)

    return accepted


def trust_root(session: Session, actor: Actor) -> None:
    """The owner says that the disk of the last check is the right one.

    Exactly that disk: when yet another one is there at the next check, Filamentry asks again. No
    file is touched here; the check that follows treats absent files like any others. Without an
    open question, also because the known disk is back, there is nothing to confirm.
    """
    folder = watched.lock_folder(session)

    if folder.state != FolderState.OTHER_DISK or folder.other_identity is None:
        return

    folder.root_identity = folder.other_identity
    folder.other_identity = None
    set_state(folder, FolderState.CHECKING, utc_now())
    request_scan(session)
    words = history_text.folder_confirmed(watched.folder_name())
    history.log(
        session,
        actor,
        "folder.trusted",
        words.sentence,
        words.detail,
        target_type="watched_folder",
    )
