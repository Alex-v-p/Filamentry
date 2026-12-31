"""One alert for a folder that has been out of reach, or on another disk, for a day.

``docs/design/D3.md``, "Offline", "Another disk" and "Another disk or share in a subfolder". The
watched folder itself and every subfolder with a question have their own.
"""

from datetime import datetime, timedelta
from enum import StrEnum

from sqlalchemy.orm import Session

from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertCategory, AlertSignal, Severity
from filamentry.core.clock import local_timezone
from filamentry.imports.models import WatchedSubfolder
from filamentry.imports.watched_scope import AnyFolder, id_of, name_of, place_inside

ALERT_AFTER = timedelta(hours=24)


class LostReason(StrEnum):
    UNREACHABLE = "unreachable"
    OTHER_DISK = "other_disk"


def keep_alert(
    session: Session,
    record: AnyFolder | WatchedSubfolder,
    folder: AnyFolder,
    reason: LostReason | None,
    now: datetime,
) -> None:
    """Call with the state of every check and answer. ``reason`` None: it is back, or answered.

    ``record`` is the folder itself, or a share in it.
    """
    folder_name = name_of(folder)
    folder_id = id_of(folder)
    subfolder = place_inside(folder, record.path) if isinstance(record, WatchedSubfolder) else None
    incident_key = ":".join(["folder", *([str(folder_id)] if folder_id else []), subfolder or ""])

    if reason is None:
        if record.alerted_reason is not None:
            alerts.resolve(session, incident_key, now)

        record.alerted_reason = None
        record.lost_since = None
        record.lost_reason = None
        record.reason_since = None
        return

    record.lost_since = record.lost_since or now

    if record.lost_reason != reason or record.reason_since is None:
        record.lost_reason = reason
        record.reason_since = now

    # Said already. An alert says something else only when that is true for a day as well.
    is_first = record.alerted_reason is None
    waits_since = record.lost_since if is_first else record.reason_since

    if record.alerted_reason == reason or now - waits_since < ALERT_AFTER:
        return

    place = f"{subfolder} in {folder_name}" if subfolder else folder_name
    since = f"{record.reason_since.astimezone(local_timezone()):%A %H:%M}"

    if reason is LostReason.OTHER_DISK:
        title = f"{subfolder or folder_name} is on another disk"
        detail = f"{place} has been on another disk since {since}. Nothing was removed."
    else:
        title = f"{subfolder or folder_name} can't be reached"
        detail = f"{place} hasn't been reachable since {since}. Nothing was removed."

    alerts.report(
        session,
        AlertSignal(
            finding_key=f"{incident_key}:{reason}:{now.isoformat()}",
            incident_key=incident_key,
            category=AlertCategory.FOLDER_OUT_OF_REACH,
            severity=Severity.WARNING,
            title=title,
            detail=detail,
            observed_at=now,
            started_at=record.lost_since,
            evidence={"folder": folder_name, "subfolder": subfolder, "reason": reason},
            # The imports module writes the history about its folder.
            has_own_entry=True,
        ),
    )
    record.alerted_reason = reason
