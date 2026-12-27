""" "Save pictures of my next print for a trial" (D7).

Off until the owner asks for it, then for one print of his own printer, the running one or else the
next. It only keeps pictures that the app has already: nothing is sent to the printer, and no model
looks at them here. They stay on the server until their day, or until the owner deletes them.
"""

import errno
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import Actor, LinkedItem
from filamentry.ai import detection_history, detection_print, frames, pictures, printer_clock
from filamentry.ai.contracts import SavedPrintState, TrialKind
from filamentry.ai.coverage_rules import LOOK_EVERY
from filamentry.ai.detection_print import PrintFacts
from filamentry.ai.models import SavedPicture, SavedPrint, Trial, TrialPicture
from filamentry.ai.pictures import SAVED_FOLDER, PictureOrigin
from filamentry.ai.schemas_detection import SaveBlock, SavedPrintOut, SavedPrints, SavePrintRequest
from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.disk import GB, DiskFullError, free_bytes
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.core.ids import new_id
from filamentry.printer import service as printer
from filamentry.printer.contracts import CameraFrame, SourceKind

logger = logging.getLogger(__name__)

MOST_DAYS = 90
# Saving stops here, long before the disk is too full for files.
LEAST_FREE = GB

_OPEN = (SavedPrintState.WAITING, SavedPrintState.SAVING)

_BLOCKED = {
    SaveBlock.DEMO_PICTURES: "Pictures of the recorded demo can't be saved for a trial.",
    SaveBlock.NO_PRINTER: "There is no own printer to save pictures of.",
    SaveBlock.NO_CAMERA: "This printer has no camera.",
    SaveBlock.DISK_FULL: "The disk is nearly full. Free some space first.",
}


def _today() -> date:
    return utc_now().astimezone(local_timezone()).date()


# ── What the page shows ─────────────────────────────────────────────────────────────────────────
def listed(session: Session) -> SavedPrints:
    """Newest first, without those that were turned off before a print began."""
    rows = session.scalars(
        select(SavedPrint)
        .where(SavedPrint.state.in_(_OPEN) | SavedPrint.attempt_id.is_not(None))
        .order_by(SavedPrint.created_at.desc(), SavedPrint.id.desc())
    )

    return SavedPrints(blocked_by=blocked_by(session), items=[_shown(session, row) for row in rows])


def blocked_by(session: Session) -> SaveBlock | None:
    followed = printer.source_state(session)

    if followed.kind is SourceKind.DEMO:
        return SaveBlock.DEMO_PICTURES

    if followed.printer_id is None:
        return SaveBlock.NO_PRINTER

    if not detection_print.has_camera(printer.get_printer(session, followed.printer_id)):
        return SaveBlock.NO_CAMERA

    return None if _has_room() else SaveBlock.DISK_FULL


def _has_room() -> bool:
    free = free_bytes()

    return free is None or free >= LEAST_FREE


def _shown(session: Session, row: SavedPrint) -> SavedPrintOut:
    count, size_bytes = _saved_so_far(session, row.id)

    return SavedPrintOut(
        id=row.id,
        state=SavedPrintState(row.state),
        attempt_id=row.attempt_id,
        name=_name_of(session, row),
        max_bytes=row.max_bytes,
        last_day=row.last_day,
        started_at=row.started_at,
        ended_at=row.ended_at,
        pictures=count,
        size_bytes=size_bytes,
        in_trial=_in_trial(session, row.id),
    )


def _saved_so_far(session: Session, saved_print_id: UUID) -> tuple[int, int]:
    """How many pictures, and their bytes as they were really written."""
    count, size_bytes = session.execute(
        select(func.count(), func.coalesce(func.sum(SavedPicture.size_bytes), 0)).where(
            SavedPicture.saved_print_id == saved_print_id
        )
    ).one()

    return count, int(size_bytes)


def _in_trial(session: Session, saved_print_id: UUID) -> int:
    """How many of them the owner's trial has a copy of. Those stay there."""
    copies = select(TrialPicture.sha256).join(Trial, Trial.id == TrialPicture.trial_id)
    in_own_trial = copies.where(
        Trial.kind == TrialKind.OWN,
        TrialPicture.origin == PictureOrigin.OWN_PRINTER,
        TrialPicture.removed_at.is_(None),
    )

    return (
        session.scalar(
            select(func.count()).where(
                SavedPicture.saved_print_id == saved_print_id,
                SavedPicture.sha256.in_(in_own_trial),
            )
        )
        or 0
    )


def _name_of(session: Session, row: SavedPrint) -> str | None:
    if row.attempt_id is None:
        return None

    facts = detection_print.facts_of(session, row.attempt_id)

    return None if facts is None else facts.name


# ── Turning it on and off ───────────────────────────────────────────────────────────────────────
def save_next(session: Session, actor: Actor, wanted: SavePrintRequest) -> SavedPrintOut:
    printer_id = _require_can_save(session, wanted.last_day)
    row = SavedPrint(
        printer_id=printer_id,
        state=SavedPrintState.WAITING,
        max_bytes=wanted.max_bytes,
        last_day=wanted.last_day,
    )
    session.add(row)
    session.flush()
    # The running one from now on, without the pictures that were there already.
    _begin_if_printing(session, row, since=printer_clock.now_at(session, printer_id))
    detection_history.saving_switched(
        session,
        actor,
        turned_on=True,
        saved_print_id=row.id,
        max_bytes=row.max_bytes,
        last_day=row.last_day,
        can_undo=True,
    )

    return _shown(session, row)


def _require_can_save(session: Session, last_day: date) -> UUID:
    block = blocked_by(session)

    if block is not None:
        raise ConflictError(_BLOCKED[block], code=block)

    today = _today()

    if not today <= last_day <= today + timedelta(days=MOST_DAYS):
        raise InvalidInputError(
            f"Choose a day from today, at most {MOST_DAYS} days ahead.", code="day_out_of_range"
        )

    printer_id = printer.source_state(session).printer_id
    assert printer_id is not None  # noqa: S101 - ``blocked_by`` refuses without a printer

    # Two at once: the second one waits here and then finds the first.
    printer.get_printer(session, printer_id, lock=True)
    is_busy = session.scalar(
        select(SavedPrint.id).where(
            SavedPrint.printer_id == printer_id, SavedPrint.state.in_(_OPEN)
        )
    )

    if is_busy is not None:
        raise ConflictError("Pictures of a print are being saved already.", code="already_saving")

    return printer_id


def _locked(session: Session, saved_print_id: UUID) -> SavedPrint:
    row = session.get(SavedPrint, saved_print_id, with_for_update=True, populate_existing=True)

    if row is None:
        raise NotFoundError("These saved pictures are gone.")

    return row


def stop(session: Session, actor: Actor, saved_print_id: UUID) -> SavedPrintOut:
    """What was saved so far stays. The print goes on: nothing is sent to a printer."""
    row = _locked(session, saved_print_id)

    if row.state in _OPEN:
        was_waiting = row.state == SavedPrintState.WAITING
        _end(row, SavedPrintState.STOPPED)
        session.flush()
        detection_history.saving_switched(
            session,
            actor,
            turned_on=False,
            saved_print_id=row.id,
            max_bytes=row.max_bytes,
            last_day=row.last_day,
            can_undo=was_waiting,
        )

    return _shown(session, row)


def _end(row: SavedPrint, state: SavedPrintState) -> None:
    row.state = state
    row.ended_at = utc_now()


# For the undo from the history (``detection_undo``), which writes its own entry.
def is_open(session: Session, saved_print_id: UUID) -> bool:
    row = session.get(SavedPrint, saved_print_id)

    return row is not None and row.state in _OPEN


def close(session: Session, saved_print_id: UUID) -> None:
    _end(_locked(session, saved_print_id), SavedPrintState.STOPPED)
    session.flush()


def open_again(session: Session, saved_print_id: UUID) -> None:
    row = _locked(session, saved_print_id)
    printer_id = _require_can_save(session, row.last_day)

    if printer_id != row.printer_id:
        raise ConflictError(_BLOCKED[SaveBlock.NO_PRINTER], code=SaveBlock.NO_PRINTER)

    row.state = SavedPrintState.WAITING if row.attempt_id is None else SavedPrintState.SAVING
    row.ended_at = None
    session.flush()


def delete(session: Session, actor: Actor, saved_print_id: UUID) -> int:
    """Exactly the pictures of this print. Copies in a trial stay there."""
    row = _locked(session, saved_print_id)

    if row.state in _OPEN:
        raise ConflictError("Stop saving first.", code="still_saving")

    print_item = None

    if row.attempt_id is not None:
        print_item = LinkedItem("attempt", row.attempt_id, _name_of(session, row))

    count = _remove(session, row)
    detection_history.saved_pictures_deleted(
        session, actor, saved_print_id=saved_print_id, print_item=print_item, count=count
    )

    return count


def _remove(session: Session, row: SavedPrint) -> int:
    paths = session.scalars(
        select(SavedPicture.path).where(SavedPicture.saved_print_id == row.id)
    ).all()
    session.delete(row)
    session.flush()
    pictures.delete_after_commit(session, paths)

    return len(paths)


# ── In the background ───────────────────────────────────────────────────────────────────────────
def follow(factory: sessionmaker[Session]) -> None:
    """One round: takes the next print, saves the newest picture, or ends."""
    with unit_of_work(factory) as session:
        rows = session.scalars(
            select(SavedPrint)
            .where(SavedPrint.state.in_(_OPEN))
            # The owner may be stopping it right now.
            .with_for_update(skip_locked=True)
        ).all()

        for row in rows:
            _follow_one(session, row)


def _follow_one(session: Session, row: SavedPrint) -> None:
    followed = printer.source_state(session)

    if followed.kind is not SourceKind.OWN or followed.printer_id != row.printer_id:
        # Never go on with another printer, or with the recording.
        _end(row, SavedPrintState.STOPPED)
        return

    if row.state == SavedPrintState.WAITING and not _begin_if_printing(session, row):
        return

    facts = None if row.attempt_id is None else detection_print.facts_of(session, row.attempt_id)

    if facts is None or facts.has_ended:
        _end(row, SavedPrintState.ENDED)
        return

    if facts.paused_since is not None or detection_print.is_before_first_layer(session, facts):
        return

    frame = printer.latest_frame(session, row.printer_id)

    if frame is not None and _is_wanted(session, row, facts, frame):
        _save(session, row, frame)


def _begin_if_printing(session: Session, row: SavedPrint, *, since: datetime | None = None) -> bool:
    """``since`` None: the print began while it was waited for, so all of it counts."""
    running = next(
        (one for one in printer.active_attempts(session) if one.printer_id == row.printer_id),
        None,
    )

    if running is None or running.simulated:
        return False

    row.attempt_id = running.attempt_id
    row.state = SavedPrintState.SAVING
    row.started_at = since or running.started_at or printer_clock.now_at(session, row.printer_id)
    session.flush()

    return True


def _is_wanted(session: Session, row: SavedPrint, facts: PrintFacts, frame: CameraFrame) -> bool:
    """One for every 30 seconds of the print, from the moment the owner asked."""
    # Never one of the recording, whatever printer the settings name.
    if frame.simulated or frame.media_type not in frames.RASTER_TYPES:
        return False

    if row.started_at is None or frame.received_at < row.started_at:
        return False

    newest_at = session.scalar(
        select(func.max(SavedPicture.taken_at)).where(SavedPicture.saved_print_id == row.id)
    )
    start = facts.started_at or facts.first_status_at

    # By their place in the rhythm: pictures come a little faster than every 30 seconds.
    return newest_at is None or _place(frame.received_at, start) > _place(newest_at, start)


def _place(moment: datetime, start: datetime) -> int:
    return (moment - start) // LOOK_EVERY


def _save(session: Session, row: SavedPrint, frame: CameraFrame) -> None:
    sha256 = pictures.file_hash(frame.data)
    is_known = session.scalar(
        select(SavedPicture.id).where(
            SavedPicture.saved_print_id == row.id, SavedPicture.sha256 == sha256
        )
    )

    # A camera that hangs gives the same picture again.
    if is_known is not None:
        return

    # Both limits are checked before anything is written.
    if _saved_so_far(session, row.id)[1] + len(frame.data) > row.max_bytes:
        _end(row, SavedPrintState.LIMIT)
        return

    if not _has_room():
        _end(row, SavedPrintState.DISK_FULL)
        return

    picture_id = new_id()

    try:
        path = pictures.save(SAVED_FOLDER, row.id, picture_id, frame.media_type, frame.data)
    except DiskFullError:
        _end(row, SavedPrintState.DISK_FULL)
        return
    except OSError as failure:
        if failure.errno in (errno.ENOSPC, errno.EDQUOT):
            _end(row, SavedPrintState.DISK_FULL)
        else:
            # The folder is out of reach, for example. The next round tries again.
            logger.error("A picture of a print can't be saved (%s)", type(failure).__name__)
        return

    session.add(
        SavedPicture(
            id=picture_id,
            saved_print_id=row.id,
            origin=PictureOrigin.OWN_PRINTER,
            taken_at=frame.received_at,
            media_type=frame.media_type,
            size_bytes=len(frame.data),
            sha256=sha256,
            path=path,
        )
    )
    session.flush()


# ── Clean-up ────────────────────────────────────────────────────────────────────────────────────
def remove_expired(factory: sessionmaker[Session]) -> None:
    """On the chosen day, on the real clock, whatever is going on."""
    today = _today()

    with unit_of_work(factory) as session:
        due = session.scalars(
            select(SavedPrint).where(SavedPrint.last_day <= today).with_for_update(skip_locked=True)
        ).all()

        for row in due:
            began_on = row.created_at.astimezone(local_timezone()).date()

            # "Until today" keeps them for the rest of today.
            if row.last_day < today or began_on < today:
                _remove(session, row)


def remove_unreferenced(factory: sessionmaker[Session]) -> None:
    pictures.remove_unreferenced(factory, SAVED_FOLDER, _paths_in_use, utc_now())


def _paths_in_use(session: Session) -> set[str]:
    return set(session.scalars(select(SavedPicture.path)))


# ── For a trial ─────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class SavedFile:
    """One saved picture. A trial takes a copy of its own."""

    id: UUID
    origin: PictureOrigin
    taken_at: datetime
    media_type: str
    sha256: str
    path: str


def pictures_for_trial(session: Session, saved_print_id: UUID) -> Sequence[SavedFile]:
    """Oldest first, locked until the copies are made."""
    _locked(session, saved_print_id)
    rows = session.scalars(
        select(SavedPicture)
        .where(SavedPicture.saved_print_id == saved_print_id)
        .order_by(SavedPicture.taken_at, SavedPicture.id)
    )

    return [
        SavedFile(
            id=row.id,
            origin=PictureOrigin(row.origin),
            taken_at=row.taken_at,
            media_type=row.media_type,
            sha256=row.sha256,
            path=row.path,
        )
        for row in rows
    ]
