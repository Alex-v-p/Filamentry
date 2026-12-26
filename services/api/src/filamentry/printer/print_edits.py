"""What the owner changes about a print besides its result: what was on the plate, and its photo."""

from collections.abc import Mapping
from typing import BinaryIO
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import InvalidInputError
from filamentry.library import service as library
from filamentry.library.contracts import RevisionRef
from filamentry.printer import facts, history, history_text, matching, photos, print_kind
from filamentry.printer.answers import answers_of, contents_changes
from filamentry.printer.attempts import for_edit
from filamentry.printer.contents import contents_of, known_plate, replace_contents
from filamentry.printer.history import About
from filamentry.printer.history_subject import part_item, subject_of
from filamentry.printer.history_text import PlateHeld
from filamentry.printer.models import Attempt


def _is_complete(
    session: Session, attempt: Attempt, before: dict[UUID, int], copies: dict[UUID, int]
) -> bool:
    """Whether these copies are all that was on the plate, when the owner did not say so."""
    if not copies:
        # Nothing on the plate is "not set", except for a print that has nothing of the library.
        match = matching.active_match(session, attempt.id)

        return match is not None and match.method == matching.NOT_IN_LIBRARY

    if attempt.contents_known:
        return True

    # Another number for a known part says nothing about the parts that are not known.
    if before:
        return False

    plate = known_plate(session, attempt.plate_id)

    return plate is None or not plate.unassigned_objects


def edit_contents(
    session: Session,
    actor: Actor,
    attempt_id: UUID,
    version: int,
    copies: dict[UUID, int],
    *,
    is_everything: bool = False,
) -> Attempt:
    """``is_everything``: the owner says that nothing else was on the plate."""
    attempt = for_edit(session, attempt_id, version)
    existing = library.revision_refs(session, list(copies))

    if set(existing) != set(copies):
        raise InvalidInputError("One of these part versions does not exist.")

    for model_id in {ref.model_id for ref in existing.values()}:
        print_kind.refuse_other_kind(session, attempt, model_id)

    before = {row.revision_id: row.copies for row in contents_of(session, attempt.id)}
    known = (is_everything and bool(copies)) or _is_complete(session, attempt, before, copies)
    known_before = attempt.contents_known

    if before == copies and known_before == known:
        return attempt

    answers_before = answers_of(session, attempt)
    replace_contents(session, attempt, copies, known=known, keep_results=True)
    attempt.updated_at = utc_now()
    facts.report_again(session, attempt)

    subject = subject_of(session, attempt)
    refs = library.revision_refs(session, [*before, *copies])
    words = history_text.contents_changed(
        actor, subject, _plate_held(refs, before, known_before), _plate_held(refs, copies, known)
    )
    # Also found from the parts that turned out not to be on it.
    taken_off = [part_item(refs[revision]) for revision in before if revision in refs]
    history.log(
        session,
        actor,
        "attempt.contents_changed",
        attempt,
        About(subject, history.used_spools(session, attempt), tuple(taken_off)),
        words,
        changes=contents_changes(answers_before, answers_of(session, attempt)),
        undo=history.while_unchanged(history.contents(attempt.id)),
        ends_undo=history.changed(history.contents(attempt.id), history.pieces(attempt.id)),
    )

    return attempt


def _plate_held(
    refs: Mapping[UUID, RevisionRef], copies: Mapping[UUID, int], is_everything: bool
) -> PlateHeld:
    held = [
        (part_item(refs[revision]), refs[revision].revision_label, number)
        for revision, number in copies.items()
        if revision in refs
    ]

    return PlateHeld(held, is_everything)


def add_photo(
    session: Session, actor: Actor, attempt_id: UUID, version: int, stream: BinaryIO
) -> Attempt:
    attempt = for_edit(session, attempt_id, version)
    previous = attempt.photo_file_id
    photo = photos.store_photo(session, stream)

    if not photos.attach_photo(session, attempt, photo):
        return attempt

    subject = subject_of(session, attempt)
    history.log(
        session,
        actor,
        "attempt.photo_added",
        attempt,
        About(subject),
        history_text.photo_added(actor, subject),
        changes={"photo_file_id": change(previous and str(previous), str(photo.file_id))},
        undo=history.while_unchanged(history.photo(attempt.id)),
        ends_undo=history.changed(history.photo(attempt.id)),
    )

    return attempt
