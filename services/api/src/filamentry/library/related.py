""" "Looks like another model": the owner links the two, or says that they aren't related.

The hint itself comes from ``imports``, which knows the shapes. Nothing is ever merged.
"""

from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import InvalidInputError, NotFoundError
from filamentry.library import history_page_text
from filamentry.library.contracts import RelatedAnswer
from filamentry.library.models import Model, RelatedModels
from filamentry.library.records import lock_models, log, model_item
from filamentry.library.undo_rows import RELATED_ROWS, rows_of
from filamentry.library.undo_values import related_value


def answer_related(
    session: Session, actor: Actor, model_id: UUID, other_id: UUID, answer: RelatedAnswer
) -> UUID | None:
    """Stores the answer for the pair, whichever of the two it was given on."""
    if model_id == other_id:
        raise InvalidInputError("Choose another model.")

    models = lock_models(session, [model_id, other_id])

    if len(models) != 2:
        raise NotFoundError("This model does not exist.")

    first_id, second_id = sorted((model_id, other_id))
    pair = session.get(RelatedModels, (first_id, second_id), populate_existing=True)
    old = pair.answer if pair else None

    if old == answer:
        return None

    before = rows_of(session, [first_id], tables=RELATED_ROWS)

    if pair is None:
        pair = RelatedModels(first_id=first_id, second_id=second_id)
        session.add(pair)

    pair.answer = answer
    pair.answered_at = utc_now()
    item, other = model_item(models[model_id]), model_item(models[other_id])
    words = history_page_text.models_related(item, other, answer)

    return log(
        session,
        actor,
        "models.linked" if answer is RelatedAnswer.LINKED else "models.kept_apart",
        item,
        words.sentence,
        words.detail,
        models=[item, other],
        before=before,
        changes={"related": change(old, answer)},
        changed_values=[related_value(first_id, second_id)],
    )


def answered_pairs(session: Session, model_id: UUID) -> dict[UUID, RelatedAnswer]:
    """The other models about which the question was answered, so that it isn't asked again."""
    pairs = session.scalars(
        select(RelatedModels).where(
            or_(RelatedModels.first_id == model_id, RelatedModels.second_id == model_id)
        )
    )

    return {
        one.second_id if one.first_id == model_id else one.first_id: RelatedAnswer(one.answer)
        for one in pairs
    }


def linked_models(session: Session, model_id: UUID) -> list[Model]:
    """The models under "Related", A to Z."""
    linked = [
        other_id
        for other_id, answer in answered_pairs(session, model_id).items()
        if answer is RelatedAnswer.LINKED
    ]

    return list(
        session.scalars(select(Model).where(Model.id.in_(linked)).order_by(Model.name, Model.id))
    )
