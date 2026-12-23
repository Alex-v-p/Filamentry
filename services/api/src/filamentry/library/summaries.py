"""One model as the list and the tiles show it."""

from collections.abc import Mapping, Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.library.contracts import Reason
from filamentry.library.schemas_browse import ModelSummary


def model_summaries(
    session: Session,
    model_ids: Sequence[UUID],
    reasons: Mapping[UUID, Sequence[Reason]] | None = None,
) -> list[ModelSummary]:
    raise NotImplementedError
