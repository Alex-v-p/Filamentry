"""Whether a revision fits: the owner's verdicts, from "Did it fit?" and from a print."""

from dataclasses import replace
from datetime import date, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import exists, or_, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import CHANGED_SINCE, Actor, LinkedItem
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import InvalidInputError
from filamentry.core.settings import get_settings
from filamentry.library import history_page_text, history_text, in_use
from filamentry.library.contracts import FitLinkEnd, FitNote, FitReason, FitResult, FitSave
from filamentry.library.history_text import FieldChange
from filamentry.library.in_use import KeptChoice, choose, keep_in_use
from filamentry.library.indexing import reindex
from filamentry.library.models import FitRecord, PrintRecord, Revision
from filamentry.library.records import (
    check_is_there,
    get_revision,
    lock_revision,
    log,
    model_item,
    named_part,
    part_item,
    revision_item,
)
from filamentry.library.sizes import change_measured_size, size_in_words
from filamentry.library.text import text_or_none
from filamentry.library.undo_rows import rows_of
from filamentry.library.undo_values import (
    fit_record_value,
    revision_unused,
    revision_value,
)

# Why an added revision can't be taken back once somebody said how it fits.
_FIT_RECORDED = "fit_recorded"


def local_day(moment: datetime) -> date:
    return moment.astimezone(ZoneInfo(get_settings().timezone)).date()


def local_today() -> date:
    return local_day(utc_now())


def _check_day(noted_on: date) -> None:
    # A typing mistake in the year would otherwise outrank every later verdict.
    if noted_on > local_today():
        raise InvalidInputError("The date of a verdict cannot be in the future.")


def current_fit_record(session: Session, revision_id: UUID) -> FitRecord | None:
    """The verdict that is the fit of the revision: the latest one by date."""
    return session.scalars(
        select(FitRecord)
        .where(FitRecord.revision_id == revision_id, FitRecord.replaced_at.is_(None))
        .order_by(FitRecord.noted_on.desc(), FitRecord.created_at.desc(), FitRecord.id.desc())
        .limit(1)
    ).first()


def _that_counts(session: Session, revision_id: UUID) -> Revision:
    """An older print can be of a revision that became one with another when parts were merged. The
    verdict is about the one that is left."""
    revision = get_revision(session, revision_id)

    return get_revision(session, revision.merged_into_id) if revision.merged_into_id else revision


def _follow_records(session: Session, revision: Revision) -> None:
    session.flush()
    current = current_fit_record(session, revision.id)
    revision.fit = FitResult.UNTESTED if current is None else current.verdict


def add_fit_record(session: Session, revision: Revision, note: FitNote) -> FitRecord:
    """Stores a verdict; the one with the latest date becomes the fit of the revision."""
    record = FitRecord(
        revision_id=revision.id,
        verdict=note.verdict,
        note=note.note,
        noted_on=note.noted_on,
        attempt_id=note.attempt_id,
        reasons=[],
    )
    session.add(record)
    _follow_records(session, revision)

    return record


# --- A verdict that comes with a print ----------------------------------------------------------


def values_changed_by_fit(session: Session, note: FitNote) -> dict[str, str]:
    """The ``ends_undo`` of the caller's entry about this verdict. Ask before ``record_fit``.

    It locks nothing, so a caller can also ask it before it locks spools.
    """
    revision = _that_counts(session, note.revision_id)
    has_later_verdict = session.scalar(
        select(
            exists().where(
                FitRecord.revision_id == revision.id,
                FitRecord.noted_on > note.noted_on,
                FitRecord.replaced_at.is_(None),
            )
        )
    )
    ends_undo = {revision_unused(revision.id): _FIT_RECORDED}

    if revision.fit != note.verdict and not has_later_verdict:
        ends_undo[revision_value(revision.id, "fit")] = CHANGED_SINCE

    return ends_undo


@in_use.announced(in_use.of_fit)
def record_fit(
    session: Session,
    actor: Actor,
    note: FitNote,
    *,
    record_event: bool = True,
) -> UUID:
    """Adds a verdict. The one with the latest date is the revision's fit.

    Saying again what is already the last word for that day changes nothing.

    ``record_event`` False: the verdict is part of something the caller records itself, such as
    confirming a print. That entry needs ``values_changed_by_fit`` in its ``ends_undo``.
    """
    model, part, revision = lock_revision(session, note.revision_id)
    revision = _that_counts(session, revision.id)
    _check_day(note.noted_on)

    text = (note.note or "").strip() or None
    last = session.scalars(
        select(FitRecord)
        .where(
            FitRecord.revision_id == revision.id,
            FitRecord.noted_on == note.noted_on,
            FitRecord.replaced_at.is_(None),
        )
        .order_by(FitRecord.created_at.desc(), FitRecord.id.desc())
        .limit(1)
    ).first()

    if last is not None and (last.verdict, last.note, last.attempt_id) == (
        note.verdict,
        text,
        note.attempt_id,
    ):
        return last.id

    before = rows_of(session, [model.id])
    previous = FitResult(revision.fit)

    with keep_in_use(session, part.id) as kept:
        record = add_fit_record(session, revision, replace(note, note=text))

    now = FitResult(revision.fit)

    # The fit is still the one an older entry set when this verdict changed nothing about it, so
    # that entry can still be undone.
    changed_value = (
        fit_record_value(record.id) if now is previous else revision_value(revision.id, "fit")
    )

    if record_event:
        owner = history_text.piece(model_item(model), named_part(model, part))

        if now is previous:
            words = history_text.fit_noted(owner, revision.label, note.verdict, note.noted_on, now)
        else:
            words = history_text.fit_set(owner, revision.label, previous, now)

        item = revision_item(model, part, revision)
        log(
            session,
            actor,
            "revision.fit_recorded",
            item,
            words.sentence,
            words.detail,
            models=[model_item(model)],
            before=before,
            items=[item, part_item(model, part), *_tried_on(note.attempt_id)],
            changes={"fit": change(previous, now)} if now is not previous else {},
            facts={
                "fit_record_id": str(record.id),
                "verdict": note.verdict,
                "note": text,
                "noted_on": note.noted_on.isoformat(),
            },
            changed_values=[changed_value, *kept.changed_values],
            ends_undo={revision_unused(revision.id): _FIT_RECORDED},
        )

    reindex(session, model.id)

    return record.id


def _tried_on(attempt_id: UUID | None) -> list[LinkedItem]:
    # The library does not know what the print module calls its print.
    return [LinkedItem("attempt", attempt_id, None)] if attempt_id else []


@in_use.announced(in_use.of_fits_of_print)
def clear_fit_of_print(session: Session, attempt_id: UUID, why: FitLinkEnd) -> None:
    """A print that gave a fit result turned out to be about something else (D2, "Fit result").

    The result stays with its revision, without the print, when the piece was of this model. Else
    the revision becomes "Not checked", but only when this print gave the result that counts.
    A repeat changes nothing. The module of the print writes the history.
    """
    records = session.scalars(
        select(FitRecord).where(FitRecord.attempt_id == attempt_id, FitRecord.replaced_at.is_(None))
    ).all()

    for revision_id in sorted({record.revision_id for record in records}):
        model, part, revision = lock_revision(session, revision_id)

        with keep_in_use(session, part.id):
            _clear_fit(session, revision, attempt_id, why)

        reindex(session, model.id)


def _clear_fit(session: Session, revision: Revision, attempt_id: UUID, why: FitLinkEnd) -> None:
    current = current_fit_record(session, revision.id)
    records = session.scalars(
        select(FitRecord).where(
            FitRecord.revision_id == revision.id, FitRecord.replaced_at.is_(None)
        )
    ).all()

    if why in (FitLinkEnd.OTHER_REVISION, FitLinkEnd.NOT_GOOD):
        for record in records:
            if record.attempt_id == attempt_id:
                record.attempt_id = None

        return

    gave_the_fit = current is not None and current.attempt_id == attempt_id

    for record in records:
        if gave_the_fit or record.attempt_id == attempt_id:
            record.replaced_at = utc_now()

    _follow_records(session, revision)


# --- "Did it fit?" ------------------------------------------------------------------------------


@in_use.announced(in_use.of_revision)
def save_fit(session: Session, actor: Actor, revision_id: UUID, save: FitSave) -> UUID | None:
    """The whole form in one save with one entry. The answer replaces the earlier one.

    "Not checked" keeps everything else as it was stored. None: nothing changed.
    """
    model, part, revision = lock_revision(session, revision_id)
    check_is_there(part, revision)
    revision.check_version(save.version)
    _check_reasons(save)
    before = rows_of(session, [model.id])
    earlier = current_fit_record(session, revision.id)
    wanted = _wanted_record(revision, earlier, save)
    _check_print(session, wanted, earlier)
    _check_day(wanted.noted_on)
    old_fit = FitResult(revision.fit)
    changes: dict[str, dict[str, Any]] = {}
    lines: list[FieldChange] = []

    with keep_in_use(session, part.id) as kept:
        if earlier is None or _said(earlier) != _said(wanted):
            _replace_record(session, revision, wanted)
            changes["fit"] = change(old_fit, save.verdict)

        if save.verdict is not FitResult.UNTESTED:
            lines = _save_note_and_size(revision, save, changes)

        if save.verdict is FitResult.FIT_CONFIRMED and save.use_now:
            _use_from_now_on(session, revision, kept, changes)

    if not changes:
        return None

    # The verdict stands in another table; the version of the revision still has to move.
    revision.updated_at = utc_now()
    item = revision_item(model, part, revision)
    owner = history_text.piece(model_item(model), named_part(model, part))
    words = history_page_text.fit_saved(owner, revision.label, (old_fit, save.verdict), lines)
    event_id = log(
        session,
        actor,
        "revision.fit_recorded",
        item,
        words.sentence,
        words.detail,
        models=[model_item(model)],
        before=before,
        items=[item, part_item(model, part), *_tried_on(wanted.attempt_id)],
        changes=changes,
        facts={
            "verdict": save.verdict,
            "reasons": list(wanted.reasons),
            "noted_on": wanted.noted_on.isoformat(),
        },
        changed_values=[
            *[
                revision_value(revision.id, field)
                for field in ("fit", "notes", "size")
                if field in changes
            ],
            *kept.changed_values,
        ],
        ends_undo={revision_unused(revision.id): _FIT_RECORDED},
    )
    reindex(session, model.id)

    return event_id


def _check_reasons(save: FitSave) -> None:
    if {FitReason.TOO_TIGHT, FitReason.TOO_LOOSE} <= set(save.reasons):
        raise InvalidInputError("It can't be too tight and too loose. Choose one.")


def _check_print(session: Session, wanted: FitRecord, earlier: FitRecord | None) -> None:
    """ "Which print did you try?" only offers prints of this revision.

    What was stored already stays valid: that answer can be older than the record of its print.
    """
    if wanted.attempt_id is None or (earlier and wanted.attempt_id == earlier.attempt_id):
        return

    is_of_revision = session.scalar(
        select(
            exists().where(
                PrintRecord.attempt_id == wanted.attempt_id,
                PrintRecord.revision_id == Revision.id,
                or_(
                    Revision.id == wanted.revision_id,
                    Revision.merged_into_id == wanted.revision_id,
                ),
            )
        )
    )

    if not is_of_revision:
        raise InvalidInputError("Choose a print of this revision.")


def _wanted_record(revision: Revision, earlier: FitRecord | None, save: FitSave) -> FitRecord:
    """Not in the session yet, so that it can be compared with the earlier answer."""
    if save.verdict is FitResult.UNTESTED:
        return FitRecord(
            revision_id=revision.id,
            verdict=save.verdict,
            note=earlier.note if earlier else None,
            noted_on=earlier.noted_on if earlier else local_today(),
            attempt_id=earlier.attempt_id if earlier else None,
            reasons=list(earlier.reasons) if earlier else [],
            other_reason=earlier.other_reason if earlier else None,
        )

    is_poor = save.verdict is FitResult.POOR_FIT

    return FitRecord(
        revision_id=revision.id,
        verdict=save.verdict,
        note=None,
        noted_on=save.noted_on or local_today(),
        attempt_id=save.attempt_id,
        reasons=[one for one in FitReason if one in save.reasons] if is_poor else [],
        other_reason=text_or_none(save.other_reason) if is_poor else None,
    )


def _said(record: FitRecord) -> tuple[object, ...]:
    return (
        record.verdict,
        record.noted_on,
        record.attempt_id,
        list(record.reasons),
        record.other_reason,
    )


def _replace_record(session: Session, revision: Revision, wanted: FitRecord) -> None:
    """An answer on this form always counts, also with an earlier date than the one before."""
    for record in session.scalars(
        select(FitRecord).where(
            FitRecord.revision_id == revision.id, FitRecord.replaced_at.is_(None)
        )
    ):
        record.replaced_at = utc_now()

    session.add(wanted)
    _follow_records(session, revision)


def _save_note_and_size(
    revision: Revision, save: FitSave, changes: dict[str, dict[str, Any]]
) -> list[FieldChange]:
    """The note of the revision is one text, wherever it is written."""
    lines = []
    old_note, note = text_or_none(revision.notes), text_or_none(save.note)

    if note != old_note:
        revision.notes = note
        changes["notes"] = change(old_note, note)
        lines.append(history_text.field_change("notes", changes["notes"]))

    old_size = change_measured_size(revision, save.measured)

    if old_size != save.measured:
        changes["size"] = change(size_in_words(old_size), size_in_words(save.measured))
        lines.append(history_text.field_change("size", changes["size"]))

    return lines


def _use_from_now_on(
    session: Session, revision: Revision, kept: KeptChoice, changes: dict[str, dict[str, Any]]
) -> None:
    if revision.preferred_at is not None and not revision.kept_by_app:
        return

    old = get_revision(session, kept.in_use[revision.part_id])
    choose(session, revision, kept)
    changes["preferred"] = change(old.label, revision.label)
