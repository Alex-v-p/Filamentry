"""What the printer module has of the demo data: counting it and taking it away.

No history entry: the demo module writes one for loading and removing as a whole. A print is demo
when it was stored as such (``print_kind``). The owner's own print of a sample model stays, with the
names it had; so does the row of the demo printer while one of those stands on it.
"""

import logging
import shutil
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from sqlalchemy import delete, event, func, or_, select, update
from sqlalchemy.orm import Session

from filamentry.library import service as library
from filamentry.printer import filament_use, frames, kept_pictures
from filamentry.printer.contracts import AttemptOrigin
from filamentry.printer.models import (
    Attempt,
    AttemptJob,
    Frame,
    Job,
    Match,
    Observation,
    Printer,
    Stretch,
    UndoStep,
)
from filamentry.printer.photos import PHOTO_HOLDER
from filamentry.spools import service as spools

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DemoPrints:
    prints: int
    # Of those, by the owner's own hand.
    logged_by_owner: int
    own_prints: int


def count_demo(session: Session) -> DemoPrints:
    by_hand = func.count().filter(Attempt.origin == AttemptOrigin.MANUAL)
    rows = {
        is_demo: (prints, logged)
        for is_demo, prints, logged in session.execute(
            select(Attempt.simulated, func.count(), by_hand)
            .where(Attempt.merged_into_id.is_(None), Attempt.removed_at.is_(None))
            .group_by(Attempt.simulated)
        )
    }
    prints, logged = rows.get(True, (0, 0))

    return DemoPrints(prints=prints, logged_by_owner=logged, own_prints=rows.get(False, (0, 0))[0])


def lock_demo_printers(session: Session) -> list[UUID]:
    """Waits for a look that is being stored; the next one finds no printer any more."""
    return list(
        session.scalars(
            select(Printer.id).where(Printer.simulated).order_by(Printer.id).with_for_update()
        )
    )


def lock_prints_and_spools(
    session: Session, planned_run_ids: Collection[UUID], sample_spool_ids: Collection[UUID]
) -> None:
    """After the demo printers. The demo prints, every open print and those of the planned prints,
    and then every spool: each of the two in one go, like everybody who needs several of them."""
    prints = session.scalars(
        select(Attempt.id).where(
            or_(Attempt.simulated, Attempt.planned_run_id.in_(planned_run_ids))
        )
    ).all()
    filament_use.hold_prints(session, {*prints, *filament_use._open_print_ids(session)})
    stock = spools.list_stock(session)
    spools.lock_for_settlements(
        session, planned_run_ids, {*sample_spool_ids, *(one.spool_id for one in stock)}
    )


def demo_print_ids(session: Session) -> list[UUID]:
    return list(session.scalars(select(Attempt.id).where(Attempt.simulated).order_by(Attempt.id)))


def remove_demo(
    session: Session, demo_printer_ids: Collection[UUID], *, still_named: Collection[UUID]
) -> None:
    """After ``ai``, ``alerts`` and ``spools``, which ask this module which prints are demo.

    ``still_named``: printers that another module still refers to.
    """
    attempts = demo_print_ids(session)
    _remove_prints(session, attempts)
    _remove_printers(session, demo_printer_ids, still_named)
    session.expire_all()


def _remove_prints(session: Session, attempt_ids: list[UUID]) -> None:
    photos = session.execute(
        select(Attempt.id, Attempt.photo_file_id).where(Attempt.id.in_(attempt_ids))
    ).all()
    _remove_undo_steps(session, set(attempt_ids))

    session.execute(delete(Match).where(Match.attempt_id.in_(attempt_ids)))
    # The gap is a fact about the printer; one of an own print never points here.
    session.execute(delete(Stretch).where(Stretch.attempt_id.in_(attempt_ids)))
    session.execute(
        update(Attempt).where(Attempt.merged_into_id.in_(attempt_ids)).values(merged_into_id=None)
    )
    # Its contents, slots, earlier jobs and pairs go with it.
    session.execute(delete(Attempt).where(Attempt.id.in_(attempt_ids)))

    for attempt_id, photo_id in photos:
        if photo_id is not None:
            library.release_file(session, PHOTO_HOLDER, attempt_id)
            library.remove_unused(session, photo_id)

    _remove_after_commit(session, [kept_pictures._folder(one) for one in attempt_ids])


def _remove_undo_steps(session: Session, attempt_ids: set[UUID]) -> None:
    """A step about an own print as well stays: that print is the owner's."""
    gone = {str(one) for one in attempt_ids}
    steps = session.execute(select(UndoStep.id, UndoStep.before)).all()
    only_demo = [
        step_id
        for step_id, before in steps
        if before and all(snapshot.get("id") in gone for snapshot in before)
    ]
    session.execute(delete(UndoStep).where(UndoStep.id.in_(only_demo)))


def _remove_printers(
    session: Session, printer_ids: Collection[UUID], still_named: Collection[UUID]
) -> None:
    has_own_print = select(Attempt.printer_id).where(Attempt.printer_id.is_not(None))
    kept = {
        *still_named,
        *session.scalars(select(Printer.id).where(Printer.id.in_(has_own_print))),
    } & set(printer_ids)
    of_own_prints = select(Attempt.observed_job_id).where(Attempt.observed_job_id.is_not(None))
    earlier_jobs = select(AttemptJob.job_id)

    for table in (Observation, Frame):
        session.execute(delete(table).where(table.printer_id.in_(printer_ids)))

    session.execute(
        delete(Stretch).where(Stretch.printer_id.in_(printer_ids), Stretch.attempt_id.is_(None))
    )
    session.execute(
        delete(Job).where(
            Job.printer_id.in_(printer_ids),
            Job.id.not_in(of_own_prints),
            Job.id.not_in(earlier_jobs),
        )
    )
    gone = set(printer_ids) - kept
    session.execute(delete(Printer).where(Printer.id.in_(gone)))

    # Only its name is needed. The recording starts anew when the demo data is loaded again.
    for printer in session.scalars(select(Printer).where(Printer.id.in_(kept))):
        printer.configured = False
        printer.provider_state = {}
        printer.signals = {}
        printer.clock_at = None
        printer.clock_wall_at = None
        printer.last_observed_at = None
        printer.frame_key = None
        printer.frame_key_since = None
        printer.telemetry_outage_open = False
        printer.camera_outage_open = False

    session.flush()
    _remove_after_commit(session, [frames._folder(one) for one in printer_ids])


def _remove_after_commit(session: Session, folders: Collection[Path]) -> None:
    """A removal that fails half-way may not have lost a picture."""
    paths = list(folders)

    def remove(_: Session) -> None:
        event.remove(session, "after_rollback", keep)

        for path in paths:
            try:
                shutil.rmtree(path)
            except FileNotFoundError:
                continue
            except OSError as failure:
                logger.error("A demo picture can't be removed (%s)", type(failure).__name__)

    def keep(_: Session) -> None:
        event.remove(session, "after_commit", remove)

    # The caller opens no savepoint after this: the end of one would count as the commit.
    event.listen(session, "after_commit", remove, once=True)
    event.listen(session, "after_rollback", keep, once=True)
