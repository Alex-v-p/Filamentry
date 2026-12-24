"""The result per model of one request for several, as the library's own routes give it."""

from filamentry.core.errors import ConflictError, DomainError, NotFoundError, Problem
from filamentry.library.contracts import BulkItem, BulkResult
from filamentry.library.schemas_names import BulkAnswer, BulkItemOut


def bulk_answer(result: BulkResult) -> BulkAnswer:
    return BulkAnswer(
        items=[_item(item) for item in result.items],
        changed=result.changed,
        event_id=result.event_id,
    )


def _item(item: BulkItem) -> BulkItemOut:
    if item.refusal is None:
        return BulkItemOut(id=item.model_id, name=item.name, state="done", problem=None)

    # Only a model that is gone has no name.
    kind: type[DomainError] = NotFoundError if item.name is None else ConflictError
    problem = Problem(
        title=kind.title,
        status=kind.status,
        code=item.refusal.code,
        detail=item.refusal.detail,
        about_key=True,
    )

    return BulkItemOut(id=item.model_id, name=item.name, state="refused", problem=problem)
