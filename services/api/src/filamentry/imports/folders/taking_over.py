""" "Replace": a folder around watched ones gets what is known of them.

Only at "Add" or "Not now". Until then the first look skips the folders inside, and they are watched
as before, so "Cancel" takes nothing away from the owner. Their files keep their path, which is
relative to the location.
"""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.core.settings import get_settings
from filamentry.imports.folder_reading import identity_of, mount_around
from filamentry.imports.folders import groups as look_groups
from filamentry.imports.folders import look_store
from filamentry.imports.folders.facts import AddPlan, LookChoices
from filamentry.imports.folders.models import FirstLook, Folder, LeftOutFile
from filamentry.imports.folders.schemas import FirstLookState
from filamentry.imports.models import ImportRecord, TurnedDownFile, WatchedFile, WatchedSubfolder
from filamentry.imports.watched_alerts import keep_alert
from filamentry.imports.watched_disk import FolderState
from filamentry.imports.watched_scope import AnyFolder, is_in, root_of
from filamentry.imports.watched_states import FileState
from filamentry.imports.watched_subfolders import SubfolderState, shares_of


def one_change_at_a_time(session: Session) -> None:
    """Call before any folder is locked: this changes which folder a file belongs to, and locks
    more than one of them."""
    session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended("imports:folders", 0))))


def being_added() -> ConflictError:
    return ConflictError(
        "Models from this folder are being added. Try again when that is done.", code="being_added"
    )


def replaced_folders(
    session: Session, choices: LookChoices, *, lock: bool = False
) -> Sequence[Folder]:
    """Those that are still watched. One can have been stopped, or added again, meanwhile."""
    if not choices.replaces:
        return []

    inside = or_(
        Folder.path.in_(choices.replaces),
        *(Folder.path.startswith(f"{place}/", autoescape=True) for place in choices.replaces),
    )
    found = select(Folder).where(inside).order_by(Folder.id)

    if lock:
        found = found.with_for_update().execution_options(populate_existing=True)

    return session.scalars(found).all()


def take_over(session: Session, outer: Folder, choices: LookChoices) -> None:
    """Call with the outer folder locked. Adds the groups that still waited to the plan."""
    if not choices.replaces:
        return

    now = utc_now()
    plan = choices.plan = choices.plan or AddPlan()
    skips = set(outer.skips) - set(choices.replaces)

    for inner in replaced_folders(session, choices, lock=True):
        look = look_store.load(session, inner.id, lock=True)

        if look is not None and look.state == FirstLookState.ADDING:
            raise being_added()

        skips |= set(inner.skips)
        _take_over_look(session, inner, look, plan)
        _take_over_disk(session, outer, inner, now)
        _take_over_left_out(session, inner.id, outer.id)

        for table in (WatchedFile, ImportRecord, TurnedDownFile):
            session.execute(
                update(table)
                .where(table.folder_id == inner.id)
                .values(folder_id=outer.id)
                .execution_options(synchronize_session=False)
            )

        session.flush()
        session.execute(delete(Folder).where(Folder.id == inner.id))

    replaced = tuple(f"{place}/" for place in choices.replaces)
    outer.skips = sorted(one for one in skips if not f"{one}/".startswith(replaced))
    session.flush()
    session.expire_all()


def _take_over_look(session: Session, inner: Folder, look: FirstLook | None, plan: AddPlan) -> None:
    """What the owner chose there stays: his answers, and what he left out. The rest waits."""
    if look is None:
        return

    choices = look_store.choices_in(look)

    if look.state == FirstLookState.DONE:
        done = choices.plan or AddPlan()
        plan.taken_over += [*done.waiting, *done.taken_over]
    else:
        groups = look_groups.groups_of(look_store.facts_in(look), choices)
        waiting = look_groups.plan_of(groups, choices, ())
        plan.waiting += waiting.waiting
        plan.left_out |= waiting.left_out
        plan.copies += waiting.copies
        _let_go_of_unread(session, inner.id)

    session.delete(look)
    session.flush()


def _let_go_of_unread(session: Session, folder_id: UUID) -> None:
    """The next check reads them as new files, and makes copies of its own."""
    rows = session.scalars(
        select(WatchedFile).where(
            is_in(folder_id),
            WatchedFile.state == FileState.OBSERVED,
            WatchedFile.model_file_id.is_(None),
            WatchedFile.stored_file_id.is_not(None),
        )
    ).all()
    look_store.take_back_copies(session, list(rows))


# --- What is known of the disk --------------------------------------------------------------------


def _take_over_disk(session: Session, outer: Folder, inner: Folder, now: datetime) -> None:
    """The outer folder has to know what was on a disk of its own, or was out of reach. Without
    that, files that nobody can look at would count as gone."""
    for share in session.scalars(select(WatchedSubfolder).where(shares_of(inner.id))).all():
        _close_alert(session, share, inner, now)
        share.folder_id = outer.id

    lost_since, lost_reason, reason_since = _close_alert(session, inner, inner, now)
    session.flush()
    known = _disk_of(outer, inner)

    if known is None:
        return

    place, disk, state = known
    is_known_already = session.scalar(
        select(WatchedSubfolder.id).where(shares_of(outer.id), WatchedSubfolder.path == place)
    )

    if is_known_already is not None:
        return

    is_inner = place == f"{inner.path}/"
    session.add(
        WatchedSubfolder(
            folder_id=outer.id,
            path=place,
            disk=disk,
            state=state,
            is_empty_confirmed=inner.is_empty_confirmed and is_inner,
            lost_since=lost_since,
            lost_reason=lost_reason,
            reason_since=reason_since,
        )
    )
    session.flush()


def _disk_of(outer: Folder, inner: Folder) -> tuple[str, str | None, SubfolderState] | None:
    """The place, its disk and its state. None: an ordinary folder that is in order."""
    # Never read, so no file of it is known.
    if inner.root_identity is None:
        return None

    place = f"{inner.path}/"
    # The next check says which of the lost states it is, and asks its question.
    out_of_reach = (place, inner.root_identity, SubfolderState.UNREACHABLE)
    root = root_of(inner)

    if root is None or identity_of(root) != inner.root_identity:
        return out_of_reach

    if inner.state == FolderState.EMPTY:
        return out_of_reach

    try:
        mount = mount_around(get_settings().watched_dir, inner.path, outer.path)
    except OSError:
        return out_of_reach

    if mount is not None:
        return (*mount, SubfolderState.AVAILABLE)

    # "It really is empty" was said, and its files aren't counted as missing yet.
    return (place, None, SubfolderState.CHECKING) if inner.is_empty_confirmed else None


def _close_alert(
    session: Session, record: AnyFolder | WatchedSubfolder, folder: Folder, now: datetime
) -> tuple[datetime | None, str | None, datetime | None]:
    """The alert names the folder that goes. Since when it is lost stays, so the next check says it
    again when that is a day ago."""
    since = (record.lost_since, record.lost_reason, record.reason_since)
    keep_alert(session, record, folder, None, now)
    record.lost_since, record.lost_reason, record.reason_since = since

    return since


# --- What was left out ----------------------------------------------------------------------------


def _take_over_left_out(session: Session, folder_id: UUID, outer_id: UUID) -> None:
    known = select(LeftOutFile.sha256).where(
        LeftOutFile.folder_id == outer_id, LeftOutFile.sha256.is_not(None)
    )
    session.execute(
        delete(LeftOutFile)
        .where(LeftOutFile.folder_id == folder_id, LeftOutFile.sha256.in_(known))
        .execution_options(synchronize_session=False)
    )
    session.execute(
        update(LeftOutFile)
        .where(LeftOutFile.folder_id == folder_id)
        .values(folder_id=outer_id)
        .execution_options(synchronize_session=False)
    )
