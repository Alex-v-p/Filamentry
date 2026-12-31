"""The answers about pieces from before the first build, given with "Make a plan" on Q21.

There is no project yet when the page asks, so here the questions name the model. The rules are
those of ``printed_before`` and ``pieces``.
"""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.planner.builds import pieces
from filamentry.planner.builds.stored import find_project, model_names
from filamentry.planner.plan_contracts import PlanRefusal, PrintedBefore
from filamentry.planner.schemas_builds import NewProject, OlderPiecesQuestion


def open_questions(session: Session, project_id: UUID) -> list[OlderPiecesQuestion]:
    model_id = find_project(session, project_id).model_id
    name = model_names(session, [model_id])[model_id]

    return [
        OlderPiecesQuestion(
            model_id=model_id,
            model_name=name,
            revision_id=one.revision_id,
            part_name=one.part_name,
            revision_label=one.revision_label,
            is_in_use=one.is_in_use,
            pieces=one.pieces,
        )
        for one in pieces.printed_before(session, [project_id])
    ]


def take_answers(session: Session, added: Sequence[tuple[UUID, NewProject]]) -> None:
    """Takes the pieces in the transaction that makes the projects. Requires ``lock_planner``.

    ConflictError, so that nothing is made: ``pieces_taken`` when fewer are left than the owner
    saw, and ``pieces_not_answered`` when a question has no answer.
    """
    asked = {project_id: open_questions(session, project_id) for project_id, _ in added}
    questions = [one for of_project in asked.values() for one in of_project]
    answers: list[PrintedBefore] = []
    unanswered = False

    for project_id, new in added:
        left = {one.revision_id: one.pieces for one in asked[project_id]}
        said = {one.revision_id: one for one in new.printed_before}

        if len(said) != len(new.printed_before):
            raise InvalidInputError("Answer each question once.")

        if any(
            one.use_them and left.get(one.revision_id, 0) < one.offered for one in said.values()
        ):
            raise pieces.pieces_taken(questions)

        # Older callers omit the whole field to ask for the questions. An explicit list
        # can now answer just some (or none), leaving the rest free for later.
        if "printed_before" not in new.model_fields_set:
            unanswered = unanswered or not left.keys() <= said.keys()
        answers += [
            PrintedBefore(project_id, one.revision_id, one.use_them, one.offered)
            for one in said.values()
            if one.revision_id in left
        ]

    if unanswered:
        raise ConflictError(
            "Say first whether the pieces you printed before count.",
            code=PlanRefusal.PIECES_NOT_ANSWERED,
            context={"questions": [one.model_dump(mode="json") for one in questions]},
        )

    pieces.take_printed_before(session, answers)
