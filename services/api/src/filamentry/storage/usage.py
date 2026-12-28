"""How much room each kind of data takes. Added up every hour and after clearing.

A kind of which a part can't be read has no size: unknown, never 0 or the size of the rest.
"""

from collections.abc import Collection
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.settings import get_settings
from filamentry.library import storage as library_files
from filamentry.storage import borrowed
from filamentry.storage.contracts import StoredKind
from filamentry.storage.folders import HIDDEN_PREFIX, files_below, size_of, total_size
from filamentry.storage.models import StorageUsage


def _is_unfinished(path: Path) -> bool:
    return path.name.startswith(HIDDEN_PREFIX)


def _picture_sizes(session: Session) -> tuple[int, int]:
    """What alerts, trials and prints use, and the recent pictures that nothing uses yet."""
    root = get_settings().pictures_dir
    in_use = borrowed.alert_and_trial_pictures(session) | borrowed.last_pictures_of_prints(session)
    used = 0
    unused = 0

    for path in files_below(root, must_read_all=True):
        if str(path.relative_to(root)) in in_use:
            used += size_of(path)
        elif not _is_unfinished(path):
            unused += size_of(path)

    return used, unused


def _are_originals_away(session: Session) -> bool:
    """A share that isn't connected leaves an empty folder, which would count as 0."""
    return library_files.holds_no_originals() and borrowed.count_originals(session) > 0


def _size_of(session: Session, kind: StoredKind) -> int | None:
    """None or ``OSError`` when it is unknown."""
    settings = get_settings()

    match kind:
        case StoredKind.ORIGINALS:
            if _are_originals_away(session):
                return None

            return total_size(settings.originals_dir)
        case StoredKind.DATABASE:
            size: int = session.execute(
                select(func.pg_database_size(func.current_database()))
            ).scalar_one()

            return size
        case StoredKind.PREVIEWS:
            return total_size(settings.derived_dir, skip=_is_unfinished)
        case StoredKind.PICTURES:
            return _picture_sizes(session)[0]
        case StoredKind.CACHE:
            being_read = total_size(settings.derived_dir) - total_size(
                settings.derived_dir, skip=_is_unfinished
            )

            return total_size(settings.cache_dir) + _picture_sizes(session)[1] + max(being_read, 0)


def count(session: Session, kinds: Collection[StoredKind] = tuple(StoredKind)) -> None:
    for kind in kinds:
        try:
            size = _size_of(session, kind)
        except OSError:
            size = None

        if size is None:
            # The earlier size may be far from true by now.
            session.execute(delete(StorageUsage).where(StorageUsage.kind == kind))
            continue

        values = {"size_bytes": size, "measured_at": utc_now()}
        session.execute(
            insert(StorageUsage)
            .values(kind=kind, **values)
            .on_conflict_do_update(index_elements=[StorageUsage.kind], set_=values)
        )


def count_everything(factory: sessionmaker[Session]) -> None:
    with unit_of_work(factory) as session:
        count(session)


def counted(session: Session) -> dict[StoredKind, StorageUsage]:
    """Empty until the first count is done. A kind whose size is unknown is left out."""
    rows = session.scalars(select(StorageUsage).execution_options(populate_existing=True))

    counted_rows = {StoredKind(row.kind): row for row in rows}
    originals = counted_rows.get(StoredKind.ORIGINALS)

    # A cached empty count cannot describe a library that now has originals.
    if (
        originals is not None
        and originals.size_bytes == 0
        and borrowed.has_nonempty_originals(session)
    ):
        del counted_rows[StoredKind.ORIGINALS]

    return counted_rows
