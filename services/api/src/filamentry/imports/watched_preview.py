"""The first scan of the whole location: one model per group of files, accepted or adjusted.

Only for the location as one folder. A chosen folder has a first look: ``folders/first_look.py``.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import InvalidInputError
from filamentry.core.ids import new_id
from filamentry.core.text import visible_text
from filamentry.imports import watched, watched_acceptance, watched_disk_answer
from filamentry.imports.models import WatchedFile
from filamentry.imports.values import file_stem, normalised_name
from filamentry.imports.watched_scope import SCAN_JOB, is_in, request_check
from filamentry.imports.watched_states import FileState

__all__ = ["SCAN_JOB", "Group", "accept_preview", "proposed_groups", "request_scan"]


@dataclass(frozen=True)
class Group:
    name: str
    paths: tuple[str, ...]


def request_scan(session: Session) -> None:
    """Every watched folder."""
    request_check(session, None, utc_now())


def proposed_groups(session: Session) -> list[Group]:
    """Files of one folder with the same name stem make one model."""
    paths = session.scalars(
        select(WatchedFile.path)
        .where(is_in(None), WatchedFile.state == FileState.PROPOSED)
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
        for row in session.scalars(
            select(WatchedFile).where(
                is_in(None), WatchedFile.path.in_(paths), ~WatchedFile.is_displaced
            )
        )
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


def answer_disk_question(session: Session, actor: Actor, question_id: UUID) -> None:
    folder = watched.lock_folder(session)
    watched_disk_answer.answer_disk_question(session, actor, folder, question_id)
