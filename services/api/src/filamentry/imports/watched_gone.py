"""Counting the absences of known files, after a completed check."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports.folder_reading import Listing
from filamentry.imports.models import WatchedFile
from filamentry.imports.watched_files import ScanSummary
from filamentry.imports.watched_moves import lock_waiting_imports, waiting_paths
from filamentry.imports.watched_scope import is_in
from filamentry.imports.watched_states import ABSENT_SCANS_BEFORE_MISSING, FileState
from filamentry.library import service as library


def note_missing(session: Session, listing: Listing, now: datetime, summary: ScanSummary) -> None:
    """Counts one absence per completed check, and only where the file could have been seen."""
    # An answer that is just being saved may give a file its place in the library. All of these are
    # locked before any row is read or changed, in the same order as that answer does.
    displaced_ids = session.scalars(
        select(WatchedFile.id).where(is_in(listing.folder_id), WatchedFile.is_displaced)
    ).all()
    waiting = lock_waiting_imports(
        session,
        *(path for path in waiting_paths(session, listing.folder_id) if is_absent(listing, path)),
        displaced_ids=displaced_ids,
    )
    still_waiting = {record.displaced_file_id or record.watched_path for record in waiting}
    looked_for = select(WatchedFile).where(
        is_in(listing.folder_id), WatchedFile.state != FileState.FORGOTTEN
    )

    for row in session.scalars(looked_for).all():
        if row.is_displaced:
            # It is gone, whatever is at its path now, unless that part can't be looked at.
            if listing.may_hold(row.path):
                continue
        else:
            if row.path in listing.files:
                # Other content that isn't read yet may be another file's.
                is_read = row.state != FileState.OBSERVED

                if is_read and row.missing_since is not None and row.model_file_id is not None:
                    library.mark_file_missing(session, row.model_file_id, False)
                    row.missing_since = None
                    summary.returned += 1

                continue

            if not is_absent(listing, row.path):
                continue

        row.absent_scans += 1

        if row.absent_scans < ABSENT_SCANS_BEFORE_MISSING:
            continue

        if row.model_file_id is None:
            # Never added, so there is nothing to keep, unless something still needs it: the history
            # the model that was made for it, and a waiting import its file, which may turn up
            # elsewhere.
            place = row.id if row.is_displaced else row.path

            if row.added_model_id is None and place not in still_waiting:
                session.delete(row)
        elif row.missing_since is None:
            library.mark_file_missing(session, row.model_file_id, True)
            row.missing_since = now
            summary.missing += 1


def is_absent(listing: Listing, path: str) -> bool:
    return path not in listing.files and not listing.may_hold(path)
