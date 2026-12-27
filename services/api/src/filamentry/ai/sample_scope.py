"""What the sample AI may do, decided in this one place (D8, "What the sample AI may touch").

It exists only with demo data loaded and without a node of the owner, and only knows the sample
models. Every caller that hands something to a provider asks ``require_models`` or
``covered_models`` first.
"""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.ai import providers
from filamentry.ai.models import Controls
from filamentry.ai.providers.base import AiProvider
from filamentry.ai.providers.sample import SampleProvider
from filamentry.core.errors import ConflictError
from filamentry.library import service as library
from filamentry.printer import demo_state

SAMPLE_ONLY = "sample_only"


class OnlySampleModelsError(ConflictError):
    code = SAMPLE_ONLY

    def __init__(self) -> None:
        super().__init__("The sample AI only knows the sample models.")


def exists(session: Session) -> bool:
    """Whether AI settings offer it. A node that is set up later ends it."""
    return demo_state.is_demo_data_loaded(session) and not providers.is_node_set_up()


def is_on(session: Session, controls: Controls) -> bool:
    """Its own switch. Whether AI is on as a whole is another question."""
    return controls.sample_ai_on and exists(session)


def is_limited(provider: AiProvider) -> bool:
    return isinstance(provider, SampleProvider)


def covered_models(
    session: Session, provider: AiProvider, model_ids: Collection[UUID]
) -> set[UUID]:
    """Those that this provider may be asked about. A node of the owner may have all of them."""
    if not is_limited(provider):
        return set(model_ids)

    return {one.id for one in library.model_summaries(session, list(model_ids)) if one.is_demo}


def require_models(session: Session, provider: AiProvider, model_ids: Collection[UUID]) -> None:
    """Refuses as a whole when one of them is the owner's own."""
    if covered_models(session, provider, model_ids) != set(model_ids):
        raise OnlySampleModelsError
