"""What ``printer`` tells about a print, so that its filament is held."""

from sqlalchemy.orm import Session

from filamentry.spools.print_contracts import PrintReport


def report_print(session: Session, report: PrintReport) -> bool:
    """Stores what is known about a print. False: nothing new, and nothing is written.

    The spools of the print follow from this and from what the owner said is in the slots, and are
    worked out at every read. Send it after every change of a print, and again now and then for the
    open ones: an estimate can become old while a print waits.

    Links the print to ``planned_run_id`` like ``link_run``. Taking a link away needs
    ``unlink_run``, because somebody has to say what the plate gets back.
    """
    raise NotImplementedError
