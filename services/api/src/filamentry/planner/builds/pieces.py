"""Which project a printed piece counts for. Never more than one."""

from collections.abc import Iterable, Sequence
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import CHANGED_SINCE, ActivityEvent, Actor, UndoRule
from filamentry.activity.sentences import change
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.library import service as library
from filamentry.planner import plan_store
from filamentry.planner.builds import failed_pieces
from filamentry.planner.builds import printed_before as before
from filamentry.planner.builds.answers import answer_row
from filamentry.planner.builds.counted import CountedPieces, PieceKey
from filamentry.planner.builds.finishing import settle_projects
from filamentry.planner.builds.progress import ProjectStanding, progress_of, standing_of
from filamentry.planner.builds.stored import item_of, lock_projects, require_open
from filamentry.planner.models import ProjectRow
from filamentry.planner.plan_contracts import PieceReason, PlanRefusal, PrintedBefore
from filamentry.planner.plan_models import PieceRow
from filamentry.planner.projects import PROJECT
from filamentry.planner.schemas_builds import (
    PieceMove,
    PiecesChanged,
    PiecesFailed,
    ProgressView,
)
from filamentry.planner.schemas_calculate import PrintedBeforeQuestion

SPARE_MOVED = "project.spare_moved"


# --- Printed before the first build ---------------------------------------------------------------


def printed_before(session: Session, project_ids: Sequence[UUID]) -> list[PrintedBeforeQuestion]:
    """What still has to be asked, without pieces that count elsewhere."""
    return before.questions(session, project_ids)


def take_printed_before(session: Session, answers: Sequence[PrintedBefore]) -> None:
    """For accepting, in its transaction: stores the answers and takes the pieces.

    ConflictError ``pieces_taken`` when there are fewer now than the owner saw.
    """
    if not answers:
        return

    # Two sessions that both saw a piece free come after each other here, and the second reads
    # what the first one took. The unique key holds even for somebody who doesn't take this lock.
    plan_store.lock_planner(session)
    projects = lock_projects(session, {one.project_id for one in answers})

    for project_id in sorted(projects, key=lambda one: (projects[one].created_at, one)):
        project = projects[project_id]
        require_open(project)
        _take_answers(session, project, [one for one in answers if one.project_id == project_id])

    settle_projects(session, projects)


def _take_answers(session: Session, project: ProjectRow, answers: list[PrintedBefore]) -> None:
    standing = standing_of(session, project)
    in_use = {part.revision_id for part in standing.parts}
    new = [
        one
        for one in answers
        if one.revision_id not in standing.answers
        or standing.answers[one.revision_id].uses_printed_before is None
    ]
    offered = {one.revision_id: len(one.pieces) for one in before.pieces_before(session, standing)}

    if any(one.use_them and offered.get(one.revision_id, 0) < one.offered for one in new):
        raise pieces_taken(before.questions(session, [project.id]))

    # The revision in use goes first: an older piece only fills what is left.
    for answer in sorted(new, key=lambda one: one.revision_id not in in_use):
        answer_printed_before(session, project, answer.revision_id, use_them=answer.use_them)

    _answer_the_rest(session, project, new, in_use)


def answer_printed_before(
    session: Session, project: ProjectRow, revision_id: UUID, *, use_them: bool
) -> None:
    """Stores one answer and takes what is free. Requires the locks of ``take_printed_before``."""
    row = answer_row(session, project, revision_id)
    row.uses_printed_before = use_them
    standing = standing_of(session, project)

    # For the revision in use "No" is only about the older pieces: what is printed now counts.
    if not any(part.revision_id == revision_id for part in standing.parts):
        row.counts = use_them

    session.flush()

    if use_them:
        _take_free_pieces(session, standing_of(session, project), {revision_id})


def _answer_the_rest(
    session: Session, project: ProjectRow, answers: list[PrintedBefore], in_use: set[UUID]
) -> None:
    """It was one question about all parts, so the answer also goes for a part of which an older
    print isn't confirmed yet. Different answers say nothing about the others."""
    said = {one.use_them for one in answers if one.revision_id in in_use}

    if len(said) != 1:
        return

    [use_them] = said

    for revision_id in sorted(in_use):
        row = answer_row(session, project, revision_id)

        if row.uses_printed_before is None:
            row.uses_printed_before = use_them

    session.flush()


def pieces_taken(questions: Sequence[BaseModel]) -> ConflictError:
    """With the questions as they are now. None: there is nothing left to ask."""
    return ConflictError(
        "Some of these pieces count for another build now. No plan was made.",
        code=PlanRefusal.PIECES_TAKEN,
        context={"questions": [one.model_dump(mode="json") for one in questions]},
    )


def _take_free_pieces(session: Session, standing: ProjectStanding, revision_ids: set[UUID]) -> int:
    keys = [
        key
        for one in before.pieces_before(session, standing)
        if one.revision_id in revision_ids
        for key in one.pieces
    ]
    project_id = standing.project.id

    try:
        with session.begin_nested():
            give_to(session, keys, project_id, PieceReason.PRINTED_BEFORE)
    except IntegrityError as error:
        raise pieces_taken(before.questions(session, [project_id])) from error

    return len(keys)


def take_late_pieces(session: Session) -> list[UUID]:
    """Older prints that were confirmed, or got their contents, after the question was answered:
    their pieces go to the oldest open project that said yes, without asking again.

    Returns the projects that got some. Doing it again changes nothing.
    """
    plan_store.lock_planner(session)
    changed = []

    for project_id in before.answered_yes(session):
        project = lock_projects(session, [project_id])[project_id]
        standing = standing_of(session, project)
        wanted = {
            standing.kept(revision_id)
            for revision_id, answer in standing.answers.items()
            if answer.uses_printed_before and standing.counts(revision_id)
        }

        if _take_free_pieces(session, standing, wanted):
            changed.append(project_id)

    settle_projects(session, changed)

    return changed


# --- Giving pieces --------------------------------------------------------------------------------


def give_to(
    session: Session, keys: Iterable[PieceKey], project_id: UUID, reason: PieceReason
) -> None:
    """New rows only: a piece that has one already breaks the unique key."""
    session.add_all(
        PieceRow(
            attempt_id=key.attempt_id,
            revision_id=key.revision_id,
            piece_number=key.number,
            project_id=project_id,
            reason=reason,
        )
        for key in keys
    )
    session.flush()


def rows_of(session: Session, attempt_id: UUID, revision_id: UUID) -> dict[int, PieceRow]:
    """By number, locked."""
    rows = session.scalars(
        select(PieceRow)
        .where(PieceRow.attempt_id == attempt_id, PieceRow.revision_id == revision_id)
        .order_by(PieceRow.piece_number)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    return {row.piece_number: row for row in rows}


def piece_value(key: PieceKey) -> str:
    """The name of a piece in the history, for Undo."""
    return f"project.piece:{key.attempt_id}:{key.revision_id}:{key.number}"


# --- Moving a spare -------------------------------------------------------------------------------


def move_spare(session: Session, actor: Actor, move: PieceMove) -> PiecesChanged:
    """Gives good spare pieces to an open project that still needs that part."""
    if move.from_project_id == move.to_project_id:
        raise InvalidInputError("Choose another project.")

    plan_store.lock_planner(session)
    projects = lock_projects(session, {move.from_project_id, move.to_project_id})
    giver, taker = projects[move.from_project_id], projects[move.to_project_id]
    require_open(taker)
    _check_move(session, giver, taker, move)

    counted = CountedPieces.read(session, giver.model_id)
    keys = [
        key
        for key in counted.of_project(giver.id)
        if (key.attempt_id, key.revision_id) == (move.attempt_id, move.revision_id)
    ][-move.count :]

    if len(keys) < move.count:
        raise ConflictError("These pieces count for another project now.", code="pieces_taken")

    stored = rows_of(session, move.attempt_id, move.revision_id)
    reasons = {key.number: stored[key.number].reason for key in keys if key.number in stored}

    for key in keys:
        if key.number in stored:
            stored[key.number].project_id = taker.id
            stored[key.number].reason = PieceReason.MOVED

    give_to(session, [key for key in keys if key.number not in stored], taker.id, PieceReason.MOVED)
    event_id = _record_move(session, actor, giver, taker, keys, reasons)
    settle_projects(session, projects)

    return PiecesChanged(
        projects=[ProgressView.of(progress_of(session, one.id)) for one in (giver, taker)],
        event_id=event_id,
    )


def _check_move(session: Session, giver: ProjectRow, taker: ProjectRow, move: PieceMove) -> None:
    giving = standing_of(session, giver)
    taking = standing_of(session, taker)
    given_part = giving.part_of(move.revision_id)
    wanted_part = taking.part_of(move.revision_id)

    if given_part is None or giving.spares()[given_part.part_id] < move.count:
        raise ConflictError("There aren't that many spares any more.", code="no_spare")

    if wanted_part is None or not taking.counts(move.revision_id):
        raise ConflictError(
            "That project uses another revision of this part.", code="other_revision"
        )

    if taking.missing()[wanted_part.part_id] < move.count:
        raise ConflictError("That project doesn't need this many.", code="not_needed")


def _record_move(
    session: Session,
    actor: Actor,
    giver: ProjectRow,
    taker: ProjectRow,
    keys: list[PieceKey],
    reasons: dict[int, str],
) -> UUID:
    ref = library.revision_refs(session, [keys[0].revision_id])[keys[0].revision_id]
    part = ref.part_name or ref.model_name
    moved = f"{len(keys)} {part}"
    source, target = item_of(session, giver), item_of(session, taker)
    names = tuple(piece_value(key) for key in keys)

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="project.spare_moved",
            target_type=PROJECT,
            target_id=taker.id,
            sentence=t"Moved {moved} from {source} to {target}",
            changes={"project": change(str(giver.id), str(taker.id))},
            facts={
                "attempt_id": str(keys[0].attempt_id),
                "revision_id": str(keys[0].revision_id),
                "numbers": [key.number for key in keys],
                # Pieces without a row counted for the project of their planned print.
                "reasons": {str(number): reason for number, reason in reasons.items()},
            },
            undo=UndoRule(possible=True, depends_on=names),
            ends_undo=dict.fromkeys(names, CHANGED_SINCE),
        ),
    )


# --- Failed later ---------------------------------------------------------------------------------


def mark_failed(session: Session, actor: Actor, failed: PiecesFailed) -> PiecesChanged:
    """Of the chosen build only, or else the spares first. The grams of the print stay as they
    are."""
    plan_store.lock_planner(session)
    refs = library.revision_refs(session, [failed.revision_id])

    if failed.revision_id not in refs:
        raise InvalidInputError("That part doesn't exist any more.")

    model_id = refs[failed.revision_id].model_id
    counted = CountedPieces.read(session, model_id)
    keys = [
        key
        for key in counted.pieces()
        if (key.attempt_id, key.revision_id) == (failed.attempt_id, failed.revision_id)
    ]

    if len(keys) < failed.count:
        raise ConflictError("There aren't that many good pieces of this print.", code="fewer_good")

    project_ids = {one for key in keys if (one := counted.project_of(key)) is not None}
    projects = lock_projects(session, project_ids)

    if failed.project_id is None:
        standings = {one.id: ProjectStanding(session, one, counted) for one in projects.values()}
        candidates = _spares_first(counted, standings, keys)
    else:
        candidates = [key for key in reversed(keys) if counted.project_of(key) == failed.project_id]

    if len(candidates) < failed.count:
        raise ConflictError(
            "This build doesn't have that many good pieces of this print.", code="fewer_good"
        )

    failing = candidates[: failed.count]
    _put_last(session, counted, keys, failing)
    event_id = failed_pieces.mark_in_print(
        session, actor, failed.attempt_id, failed.revision_id, failed.count
    )
    settle_projects(session, project_ids)

    return PiecesChanged(
        projects=[ProgressView.of(progress_of(session, one)) for one in sorted(project_ids)],
        event_id=event_id,
    )


def _spares_first(
    counted: CountedPieces, standings: dict[UUID, ProjectStanding], keys: list[PieceKey]
) -> list[PieceKey]:
    """Pieces that count nowhere, then spares, then those that a project will miss."""
    spares = {
        project_id: sum(
            count
            for part_id, count in standing.spares().items()
            if (part := standing.part_of(keys[0].revision_id)) and part.part_id == part_id
        )
        for project_id, standing in standings.items()
    }
    free, spare, missed = [], [], []

    for key in reversed(keys):
        project_id = counted.project_of(key)

        if project_id is None or not standings[project_id].counts(key.revision_id):
            free.append(key)
        elif spares[project_id] > 0:
            spares[project_id] -= 1
            spare.append(key)
        else:
            missed.append(key)

    return [*free, *spare, *missed]


def _put_last(
    session: Session, counted: CountedPieces, keys: list[PieceKey], failing: list[PieceKey]
) -> None:
    """The print only knows how many are good, so the last numbers are the ones that fail.

    Their rows stay: when the piece is called good again, it counts where it did.
    """
    order = [key for key in keys if key not in failing] + [key for key in keys if key in failing]

    if order == keys:
        return

    [attempt_id] = {key.attempt_id for key in keys}
    [revision_id] = {key.revision_id for key in keys}
    stored = rows_of(session, attempt_id, revision_id)
    # Every piece gets a row, because its number no longer says where it counts.
    places = [
        (
            counted.project_of(key),
            stored[key.number].reason if key.number in stored else PieceReason.PLANNED,
        )
        for key in order
    ]

    for key in keys:
        if key.number in stored:
            session.delete(stored[key.number])

    session.flush()

    for number, (project_id, reason) in enumerate(places, start=1):
        if project_id is not None:
            give_to(
                session,
                [PieceKey(attempt_id, revision_id, number)],
                project_id,
                PieceReason(reason),
            )
