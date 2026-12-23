"""Finished prints, as reported by the printer module or imported as history."""

from collections.abc import Collection, Sequence
from dataclasses import asdict
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP
from filamentry.core.errors import InvalidInputError
from filamentry.core.signals import Provenance
from filamentry.library.contracts import (
    ImportedPrint,
    PrintFact,
    PrintOutcome,
    UnknownContentsPrint,
)
from filamentry.library.indexing import reindex
from filamentry.library.models import Model, Part, PrintRecord, Revision
from filamentry.library.records import get_model, get_revision, log, owner_name, revision_owner


def print_fact(record: PrintRecord) -> PrintFact:
    """Only for records of an attempt; imported history has none."""
    assert record.attempt_id is not None  # noqa: S101 - the caller filters
    assert record.revision_id is not None  # noqa: S101 - the caller filters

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
    assert record.revision_id is not None  # noqa: S101 - history always names a revision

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


def unknown_contents_print(record: PrintRecord) -> UnknownContentsPrint:
    """Only for records without a revision; those always have an attempt."""
    assert record.attempt_id is not None  # noqa: S101 - the caller filters

    return UnknownContentsPrint(
        attempt_id=record.attempt_id,
        model_id=record.model_id,
        outcome=PrintOutcome(record.outcome),
        finished_at=record.finished_at,
        printer_name=record.printer_name,
        material=record.material,
        colour_name=record.colour_name,
        plate_grams=record.plate_grams,
        duration_s=record.duration_s,
        notes=record.notes,
        simulated=record.simulated,
    )


def _log_print(session: Session, revision_id: UUID, summary: str) -> None:
    """History for one affected revision."""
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


def _log_unknown_print(session: Session, model_id: UUID, summary: str) -> None:
    model = get_model(session, model_id)
    log(
        session,
        APP,
        "print.recorded",
        "model",
        model.id,
        f"{summary} of “{model.name}”; not everything on the plate is known",
        label=model.name,
    )


# One attempt has at most one report per revision, and one for what is unknown about the plate.
_ReportKey = tuple[UUID, UUID | None]
_Reports = dict[_ReportKey, PrintFact | UnknownContentsPrint]


def _known_reports(records: Sequence[PrintRecord]) -> _Reports:
    return {
        (record.model_id, record.revision_id): unknown_contents_print(record)
        if record.revision_id is None
        else print_fact(record)
        for record in records
    }


def _wanted_reports(
    session: Session,
    facts: Sequence[PrintFact],
    unknown_contents: Sequence[UnknownContentsPrint],
) -> _Reports:
    """Reads the revisions and the model, so an unknown one is refused before anything changes."""
    wanted: _Reports = {}

    for fact in facts:
        model, _ = revision_owner(session, get_revision(session, fact.revision_id))
        wanted[model.id, fact.revision_id] = fact

    for unknown in unknown_contents:
        model = get_model(session, unknown.model_id)
        wanted[model.id, None] = unknown

    return wanted


def lock_models_of_prints(
    session: Session,
    *,
    attempt_ids: Collection[UUID] = (),
    revision_ids: Collection[UUID] = (),
    model_ids: Collection[UUID] = (),
) -> None:
    """Locks the models these prints are or will be about, always in ID order.

    Call it before several verdicts and reports in one transaction. Each of them locks its own
    models, so without this two requests could wait for each other in a circle.
    """
    of_revisions = (
        select(Part.model_id)
        .join(Revision, Revision.part_id == Part.id)
        .where(Revision.id.in_(revision_ids))
    )
    # What was reported earlier may have to be taken back.
    of_attempts = select(PrintRecord.model_id).where(PrintRecord.attempt_id.in_(attempt_ids))
    named = {*model_ids, *session.scalars(of_revisions), *session.scalars(of_attempts)}

    # Unsaved changes first: the locked read replaces what the session holds.
    session.flush()
    session.scalars(
        select(Model)
        .where(Model.id.in_(named))
        .order_by(Model.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()


def record_prints(
    session: Session,
    attempt_id: UUID,
    facts: Sequence[PrintFact],
    *,
    unknown_contents: Sequence[UnknownContentsPrint] = (),
) -> None:
    """Replaces everything known about one attempt; nothing at all takes it back.

    Called again when a match is moved or undone, or when a copy turns out bad later. Give
    ``unknown_contents`` when not everything on the plate is known, one per model that may have
    been on it and the plate's own model first: an empty list alone would read as "never printed".
    """
    # Stopgap: ``uq_library_prints_unknown_contents`` has room for one of these per attempt. Once
    # it is unique per attempt and model, this line goes and every model gets its own.
    unknown_contents = unknown_contents[:1]

    named_attempts = {fact.attempt_id for fact in facts}
    named_attempts |= {unknown.attempt_id for unknown in unknown_contents}

    if named_attempts - {attempt_id}:
        raise InvalidInputError("Every print fact must belong to the same attempt.")

    if len({fact.revision_id for fact in facts}) != len(facts):
        raise InvalidInputError("An attempt lists each revision once.")

    # There may be no rows to lock yet: two first reports of an attempt wait on this instead.
    session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(str(attempt_id), 0))))
    records = session.scalars(
        select(PrintRecord)
        .where(PrintRecord.attempt_id == attempt_id)
        .execution_options(populate_existing=True)
    ).all()
    known = _known_reports(records)
    wanted = _wanted_reports(session, facts, unknown_contents)

    if known == wanted:
        return

    # Before the first new row: its foreign key would already lock a model, in any order.
    lock_models_of_prints(
        session, model_ids={model_id for model_id, _ in known.keys() | wanted.keys()}
    )

    for record in records:
        session.delete(record)

    session.flush()
    session.add_all(
        PrintRecord(**{**asdict(report), "model_id": model_id})
        for (model_id, _), report in wanted.items()
    )
    changed = [key for key in known.keys() | wanted.keys() if known.get(key) != wanted.get(key)]

    for key in sorted(changed, key=str):
        model_id, revision_id = key
        report = wanted.get(key)
        summary = f"Noted a print ({report.outcome})" if report else "Took back a print"

        if revision_id is None:
            _log_unknown_print(session, model_id, summary)
        else:
            _log_print(session, revision_id, summary)

    for model_id in sorted({model_id for model_id, _ in changed}):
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
            model_id=model.id,
            grams_provenance=None if imported.grams is None else Provenance.HISTORICAL,
        )
    )
    _log_print(session, revision.id, f"Imported a print ({imported.outcome})")
    reindex(session, model.id)
