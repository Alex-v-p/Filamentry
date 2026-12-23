"""Finished prints, as reported by the printer module or imported as history."""

from collections.abc import Sequence
from dataclasses import asdict
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP
from filamentry.core.errors import InvalidInputError
from filamentry.core.signals import Provenance
from filamentry.library.contracts import ImportedPrint, PrintFact, PrintOutcome
from filamentry.library.indexing import reindex
from filamentry.library.models import PrintRecord
from filamentry.library.records import get_model, get_revision, log, owner_name, revision_owner


def print_fact(record: PrintRecord) -> PrintFact:
    """Only for records of an attempt; imported history has none."""
    assert record.attempt_id is not None  # noqa: S101 - the caller filters

    return PrintFact(
        attempt_id=record.attempt_id,
        revision_id=record.revision_id,
        outcome=PrintOutcome(record.outcome),
        copies=record.copies,
        copies_good=record.copies_good,
        copies_failed=record.copies_failed,
        finished_at=record.finished_at,
        printer_name=record.printer_name,
        material=record.material,
        colour_name=record.colour_name,
        grams=record.grams,
        grams_provenance=(Provenance(record.grams_provenance) if record.grams_provenance else None),
        plate_grams=record.plate_grams,
        duration_s=record.duration_s,
        notes=record.notes,
        simulated=record.simulated,
    )


def imported_print(record: PrintRecord) -> ImportedPrint:
    """Only for records without an attempt."""
    return ImportedPrint(
        revision_id=record.revision_id,
        outcome=PrintOutcome(record.outcome),
        finished_at=record.finished_at,
        printer_name=record.printer_name,
        material=record.material,
        colour_name=record.colour_name,
        grams=record.grams,
        notes=record.notes,
        simulated=record.simulated,
    )


def _log_print(session: Session, revision_id: UUID, summary: str) -> UUID:
    """History for one affected revision. Returns its model, whose index needs a refresh."""
    revision = get_revision(session, revision_id)
    model, part = revision_owner(session, revision)
    name = owner_name(model, part)
    log(
        session,
        APP,
        "print.recorded",
        "revision",
        revision.id,
        f"{summary} of revision “{revision.label}” of “{name}”",
        label=f"{name} · {revision.label}",
    )

    return model.id


def record_prints(session: Session, attempt_id: UUID, facts: Sequence[PrintFact]) -> None:
    """Replaces everything known about one attempt; an empty list takes it back.

    Called again when a match is moved or undone, or when a copy turns out bad later.
    """
    if any(fact.attempt_id != attempt_id for fact in facts):
        raise InvalidInputError("Every print fact must belong to the same attempt.")

    wanted = {fact.revision_id: fact for fact in facts}

    if len(wanted) != len(facts):
        raise InvalidInputError("An attempt lists each revision once.")

    # There may be no rows to lock yet: two first reports of an attempt wait on this instead.
    session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(str(attempt_id), 0))))
    records = session.scalars(
        select(PrintRecord)
        .where(PrintRecord.attempt_id == attempt_id)
        .execution_options(populate_existing=True)
    ).all()
    known = {record.revision_id: print_fact(record) for record in records}

    if known == wanted:
        return

    # Checked before anything is written, so an unknown revision reads as not found.
    for revision_id in wanted:
        get_revision(session, revision_id)

    for record in records:
        session.delete(record)

    session.flush()
    session.add_all(PrintRecord(**asdict(fact)) for fact in facts)
    model_ids = set()

    # A fixed order, so two reports cannot wait for each other's model locks.
    for revision_id in sorted(known.keys() | wanted.keys()):
        if known.get(revision_id) == wanted.get(revision_id):
            continue

        fact = wanted.get(revision_id)
        summary = f"Noted a print ({fact.outcome})" if fact else "Took back a print"
        model_ids.add(_log_print(session, revision_id, summary))

    for model_id in sorted(model_ids):
        reindex(session, model_id)


def record_imported_print(session: Session, imported: ImportedPrint) -> None:
    """Adds history that has no attempt. The same facts twice are the same print."""
    revision = get_revision(session, imported.revision_id)
    model, _ = revision_owner(session, revision)
    get_model(session, model.id, lock=True)
    values = asdict(imported)
    same = select(PrintRecord.id).where(
        PrintRecord.attempt_id.is_(None),
        *[getattr(PrintRecord, name).is_not_distinct_from(value) for name, value in values.items()],
    )

    if session.scalar(same.limit(1)) is not None:
        return

    session.add(
        PrintRecord(
            **values,
            grams_provenance=None if imported.grams is None else Provenance.HISTORICAL,
        )
    )
    _log_print(session, revision.id, f"Imported a print ({imported.outcome})")
    reindex(session, model.id)
