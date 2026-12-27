"""The pictures that belong to an alert: at most ten, for as long as the owner chose (D7, "Review").

The database decides and a file follows: a new file is written before its row is saved, and one
that goes is removed after that is saved. What a failure leaves behind is a file without a row,
which the next clean-up takes. Rows of pictures that went by time or by the owner stay, so the
alert still says when it was seen.

A trial has its own copies, so nothing here reaches those.
"""

import contextlib
import hashlib
import logging
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID

from sqlalchemy import event, func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import CHANGED_SINCE, ActivityFilter, Actor
from filamentry.alerts import grouping, history
from filamentry.alerts.contracts import (
    PICTURES_FOLDER,
    AlertPicture,
    AlertPictureOrigin,
    KeptPicture,
    PictureGone,
)
from filamentry.alerts.models import AlertPicture as PictureRow
from filamentry.alerts.models import Finding, Incident, PictureKeeping
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.disk import has_space
from filamentry.core.errors import ChangedElsewhereError, NotFoundError
from filamentry.core.ids import new_id
from filamentry.core.restored_pictures import kept_until as kept_since_restore
from filamentry.core.settings import get_settings

logger = logging.getLogger(__name__)

MOST_PICTURES = 10
LARGEST_PICTURE_BYTES = 10_000_000
START_VALUE_S = 7 * 24 * 3600

# "I saw it too" taken back: the pictures stay this long at least (D7).
AFTER_CHANGED_ANSWER = timedelta(hours=24)

# A new file is on disk just before its row is saved, so a young one is never cleaned up.
_UNREFERENCED_AFTER = timedelta(minutes=10)

_SVG = "image/svg+xml"
_MEDIA_TYPES = frozenset({"image/jpeg", "image/png", "image/webp", _SVG})
_CONFIRMED = "confirmed"
_SINGLE_ROW = 1


# --- Saving one -----------------------------------------------------------------------------------


def _rows(session: Session, incident_id: UUID) -> list[PictureRow]:
    """Oldest first."""
    return list(
        session.scalars(
            select(PictureRow)
            .where(PictureRow.incident_id == incident_id)
            .order_by(PictureRow.taken_at, PictureRow.id)
        )
    )


def _is_acceptable(picture: AlertPicture) -> bool:
    # A drawing can carry script. Only the recording has those.
    if picture.media_type == _SVG and picture.origin is not AlertPictureOrigin.RECORDING:
        return False

    return picture.media_type in _MEDIA_TYPES and 0 < len(picture.data) <= LARGEST_PICTURE_BYTES


def _takes_no_more(incident: Incident, rows: Sequence[PictureRow]) -> bool:
    """After "Looks fine", and after the owner deleted its pictures."""
    return incident.answer == grouping.DISMISSED or any(
        row.gone_why == PictureGone.OWNER for row in rows
    )


def keep(
    session: Session, incident: Incident, picture: AlertPicture, *, finding: Finding | None
) -> None:
    """The caller holds the lock of the alert. Without ``finding``: "Picture after the alert"."""
    rows = _rows(session, incident.id)

    if _takes_no_more(incident, rows) or not _is_acceptable(picture):
        return

    sha256 = hashlib.sha256(picture.data).hexdigest()
    same = next((row for row in rows if row.sha256 == sha256), None)

    if same is not None:
        # The one after the alert turns out to show the problem too.
        if same.finding_id is None and finding is not None:
            same.finding_id = finding.id
            same.score = picture.score

        return

    path = f"{PICTURES_FOLDER}/{incident.id}/{new_id()}"

    if not _write(path, picture.data):
        return

    session.add(
        PictureRow(
            incident_id=incident.id,
            finding_id=None if finding is None else finding.id,
            origin=picture.origin,
            taken_at=picture.taken_at,
            score=picture.score,
            media_type=picture.media_type,
            size_bytes=len(picture.data),
            sha256=sha256,
            path=path,
        )
    )
    session.flush()
    _drop_one_too_many(session, incident.id)


def _write(path: str, data: bytes) -> bool:
    """A full or missing disk costs the picture, never the alert."""
    target = get_settings().pictures_dir / path

    if not has_space():
        return False

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".{target.name}.tmp")
        temporary.write_bytes(data)
        temporary.replace(target)
    except OSError as failure:
        logger.error("A picture of an alert can't be kept (%s)", type(failure).__name__)
        return False

    return True


def _drop_one_too_many(session: Session, incident_id: UUID) -> None:
    """The first and the newest stay; of the others the lowest score goes. No score goes first."""
    kept = [row for row in _rows(session, incident_id) if row.gone_at is None]

    if len(kept) <= MOST_PICTURES:
        return

    lowest = min(kept[1:-1], key=lambda row: -1.0 if row.score is None else row.score)
    session.delete(lowest)
    session.flush()
    _remove_after_commit(session, [lowest.path])


def add_after(session: Session, incident: Incident, picture: AlertPicture) -> None:
    """ "Picture after the alert": the next one, for an alert that was seen in a single picture."""
    rows = _rows(session, incident.id)

    if len(rows) != 1 or rows[0].finding_id is None or rows[0].gone_at is not None:
        return

    findings = session.scalar(
        select(func.count(Finding.id)).where(Finding.incident_id == incident.id)
    )

    if findings == 1 and picture.taken_at > rows[0].taken_at:
        keep(session, incident, picture, finding=None)


# --- Files ----------------------------------------------------------------------------------------


_TO_REMOVE = "alerts.files_to_remove"


def _remove_after_commit(session: Session, paths: Sequence[str]) -> None:
    if _TO_REMOVE not in session.info:
        session.info[_TO_REMOVE] = set()
        event.listen(session, "after_commit", _remove_what_went)

    session.info[_TO_REMOVE].update(paths)


def _remove_what_went(session: Session) -> None:
    # The end of a savepoint counts as a commit here, and stores nothing yet.
    if session.in_nested_transaction():
        return

    paths = sorted(session.info[_TO_REMOVE])
    session.info[_TO_REMOVE].clear()

    if not paths:
        return

    # What the preview of an undo took away came back with its savepoint.
    with unit_of_work() as check:
        kept = set(
            check.scalars(
                select(PictureRow.path).where(
                    PictureRow.path.in_(paths), PictureRow.gone_at.is_(None)
                )
            )
        )

    _remove([path for path in paths if path not in kept])


def _remove(paths: Sequence[str]) -> None:
    for path in paths:
        target = get_settings().pictures_dir / path

        try:
            target.unlink(missing_ok=True)
        except OSError as failure:
            # The next clean-up finds it: no row points to it any more.
            logger.error("A picture of an alert can't be removed (%s)", type(failure).__name__)
            continue

        with contextlib.suppress(OSError):
            # Only when it was the last one.
            target.parent.rmdir()


def file_of(session: Session, picture_id: UUID) -> tuple[Path, str]:
    """The file and its media type."""
    row = session.get(PictureRow, picture_id)

    if row is not None and row.gone_at is None:
        path = get_settings().pictures_dir / row.path

        if path.is_file():
            return path, row.media_type

    raise NotFoundError("This picture is no longer kept.")


def is_drawing(media_type: str) -> bool:
    return media_type == _SVG


# --- Reading --------------------------------------------------------------------------------------


def pictures_of(
    session: Session, incident_ids: Sequence[UUID]
) -> Mapping[UUID, tuple[KeptPicture, ...]]:
    """In order of time, also those that are gone."""
    found: dict[UUID, list[KeptPicture]] = defaultdict(list)

    for row in session.scalars(
        select(PictureRow)
        .where(PictureRow.incident_id.in_(incident_ids))
        .order_by(PictureRow.taken_at, PictureRow.id)
    ):
        found[row.incident_id].append(
            KeptPicture(
                id=row.id,
                taken_at=row.taken_at,
                score=row.score,
                origin=AlertPictureOrigin(row.origin),
                seen_by_finding=row.finding_id is not None,
                media_type=row.media_type,
                sha256=row.sha256,
                gone_at=row.gone_at,
                gone_why=None if row.gone_why is None else PictureGone(row.gone_why),
            )
        )

    return {incident_id: tuple(pictures) for incident_id, pictures in found.items()}


_count_trial_copies: Callable[[Session, Sequence[str]], int] | None = None


def count_trial_copies_with(count: Callable[[Session, Sequence[str]], int]) -> None:
    """See ``service.count_trial_copies_with``."""
    global _count_trial_copies
    _count_trial_copies = count


def trial_copies_of(session: Session, hashes: Sequence[str]) -> int:
    if _count_trial_copies is None or not hashes:
        return 0

    return _count_trial_copies(session, hashes)


# --- How long they stay ---------------------------------------------------------------------------


def keeping(session: Session, *, lock: bool = False) -> PictureKeeping:
    """The choice of the owner. Without one the start value counts, and nothing is stored."""
    row = session.get(PictureKeeping, _SINGLE_ROW, with_for_update=lock, populate_existing=lock)

    return row or PictureKeeping(id=_SINGLE_ROW, keep_pictures_s=START_VALUE_S, version=0)


def _answer_taken_back_at(session: Session, incident: Incident) -> datetime | None:
    """When "I saw it too" was last taken back or changed. The history is where that time is."""
    wanted = ActivityFilter(
        item_ids=(incident.id,), actions=("alert.answered", "alert.undone"), target_types=("alert",)
    )
    entries, _ = activity.list_events(session, wanted, limit=20)

    for entry in entries:
        if entry.changes.get("answer", {}).get("from") == _CONFIRMED:
            return entry.recorded_at

    return None


def kept_until(
    session: Session, incident: Incident, rows: Sequence[PictureRow], keep_s: int | None
) -> datetime | None:
    """When its pictures go, all together. None: not by time.

    Those of the recording stay as long as the demo data, and after "I saw it too" as long as the
    print. The time runs from the newest picture. An own printer is on the real clock, whichever
    source is on now.
    """
    if not rows or keep_s is None or incident.answer == _CONFIRMED:
        return None

    if any(row.origin == AlertPictureOrigin.RECORDING for row in rows):
        return None

    normally = max(row.taken_at for row in rows) + timedelta(seconds=keep_s)
    changed_at = _answer_taken_back_at(session, incident)

    return normally if changed_at is None else max(normally, changed_at + AFTER_CHANGED_ANSWER)


def kept_until_of(session: Session, incident: Incident) -> datetime | None:
    rows = [row for row in _rows(session, incident.id) if row.gone_at is None]

    return kept_until(session, incident, rows, keeping(session).keep_pictures_s)


def _too_old(
    session: Session, keep_s: int | None, now: datetime, *, lock: bool
) -> list[list[PictureRow]]:
    """Per alert the pictures whose time has passed."""
    if keep_s is None:
        return []

    # Whatever an answer adds, nothing goes before this.
    newest = func.max(PictureRow.taken_at)
    ids = session.scalars(
        select(PictureRow.incident_id)
        .where(
            PictureRow.gone_at.is_(None),
            PictureRow.origin != AlertPictureOrigin.RECORDING,
        )
        .group_by(PictureRow.incident_id)
        .having(newest <= now - timedelta(seconds=keep_s))
        .order_by(PictureRow.incident_id)
    ).all()
    incidents = select(Incident).where(Incident.id.in_(ids)).order_by(Incident.id)

    if lock:
        incidents = incidents.with_for_update().execution_options(populate_existing=True)

    found = []

    for incident in session.scalars(incidents).all():
        rows = [row for row in _rows(session, incident.id) if row.gone_at is None]
        until = kept_until(session, incident, rows, keep_s)

        if until is not None and until <= now:
            found.append(rows)

    return found


def _let_go(session: Session, rows: Sequence[PictureRow], why: PictureGone) -> None:
    now = utc_now()

    for row in rows:
        row.gone_at = now
        row.gone_why = why

    session.flush()
    paths = [row.path for row in rows]

    if why is PictureGone.TIME:
        # The data from before a restore may keep them longer. The clean-up takes them later.
        paths = [path for path in paths if not _is_from_before_restore(path)]

    _remove_after_commit(session, paths)


def _is_from_before_restore(path: str) -> bool:
    try:
        return (get_settings().pictures_dir / path).stat().st_mtime <= kept_since_restore()
    except OSError:
        return False


@dataclass(frozen=True)
class WouldGo:
    alerts: int
    pictures: int


def would_go(session: Session, keep_s: int | None) -> WouldGo:
    """What goes at once with this choice."""
    found = _too_old(session, keep_s, utc_now(), lock=False)

    return WouldGo(alerts=len(found), pictures=sum(len(rows) for rows in found))


def set_keeping(session: Session, actor: Actor, *, keep_s: int | None, version: int) -> None:
    """A shorter time takes the older ones along at once."""
    _hold_the_choice(session)
    row = keeping(session, lock=True)

    if row.keep_pictures_s == keep_s:
        return

    if version != row.version:
        raise ChangedElsewhereError(row.version)

    before = row.keep_pictures_s
    _store_keeping(session, row, keep_s)
    gone = _let_go_of_old(session, keep_s)
    history.picture_keeping_changed(session, actor, before=before, after=keep_s, deleted=gone)


def _hold_the_choice(session: Session) -> None:
    session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended("alerts-picture-keeping", 0)))
    )


def _store_keeping(session: Session, row: PictureKeeping, keep_s: int | None) -> None:
    row.keep_pictures_s = keep_s

    if row not in session:
        # ``VersionMixin`` counts from the first save on.
        row.version = 1
        session.add(row)

    session.flush()


def put_keeping_back(session: Session, *, left: int | None, earlier: int | None) -> None:
    """For an undo, which never deletes a picture: a shorter time that would do so is refused.

    Pictures can't come back, so that choice is only made in its own form, which asks first.
    """
    _hold_the_choice(session)
    row = keeping(session, lock=True)

    if row.keep_pictures_s != left:
        raise history.cannot_be_undone(CHANGED_SINCE)

    gone = would_go(session, earlier)

    if gone.pictures:
        raise history.cannot_be_undone(
            history.PICTURES_WOULD_GO, alerts=gone.alerts, pictures=gone.pictures
        )

    _store_keeping(session, row, earlier)


def _let_go_of_old(session: Session, keep_s: int | None) -> int:
    if not _too_old(session, keep_s, utc_now(), lock=False):
        return 0

    # The worker changes several alerts in an order of its own: neither waits for the other then.
    grouping.lock_all_incidents(session)
    found = _too_old(session, keep_s, utc_now(), lock=True)

    for rows in found:
        _let_go(session, rows, PictureGone.TIME)

    return sum(len(rows) for rows in found)


# --- Deleting and cleaning up ---------------------------------------------------------------------


@dataclass(frozen=True)
class Deleted:
    pictures: int
    in_trial: int


def delete_all(session: Session, actor: Actor, incident: Incident) -> Deleted:
    """For good. The caller holds the lock of the alert. A repeat finds nothing to delete."""
    rows = [row for row in _rows(session, incident.id) if row.gone_at is None]

    if not rows:
        return Deleted(0, 0)

    in_trial = trial_copies_of(session, [row.sha256 for row in rows])
    _let_go(session, rows, PictureGone.OWNER)
    history.pictures_deleted(session, actor, incident, count=len(rows))

    return Deleted(len(rows), in_trial)


def remove_old_ones(factory: sessionmaker[Session]) -> None:
    """The clean-up of the worker."""
    with unit_of_work(factory) as session:
        _let_go_of_old(session, keeping(session).keep_pictures_s)

    _remove_files_without_a_row(factory)


def _remove_files_without_a_row(factory: sessionmaker[Session]) -> None:
    root = get_settings().pictures_dir
    young = (utc_now() - _UNREFERENCED_AFTER).timestamp()
    restored_at = kept_since_restore()
    # Files first, then the database: a picture saved in between is in neither list.
    candidates = []

    for path in (root / PICTURES_FOLDER).glob("*/*"):
        with contextlib.suppress(OSError):
            if path.is_file() and restored_at < path.stat().st_mtime < young:
                candidates.append(path.relative_to(root).as_posix())

    if not candidates:
        return

    with unit_of_work(factory) as session:
        kept = set(session.scalars(select(PictureRow.path).where(PictureRow.gone_at.is_(None))))

    _remove([path for path in candidates if path not in kept])
