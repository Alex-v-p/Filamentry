"""Search results as other modules read them, with the revisions to reuse."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.library.contracts import LibraryQuery, SearchHit
from filamentry.library.models import Model
from filamentry.library.ranking import ranked_models
from filamentry.library.standings import load_standings, revision_ref


def search(
    session: Session, query: LibraryQuery, *, limit: int = 50, offset: int = 0
) -> tuple[list[SearchHit], int]:
    """The models that pass, in the asked order, and how many there are. Works without AI."""
    ranking = ranked_models(session, query)
    page = ranking.model_ids[offset : offset + limit]
    models = {model.id: model for model in session.scalars(select(Model).where(Model.id.in_(page)))}
    standings = load_standings(session, page)
    hits = []

    for position, model_id in enumerate(page, start=offset):
        model = models[model_id]
        best_revisions = tuple(
            revision_ref(model, part.part, part.best.revision)
            for part in standings.get(model_id, [])
            if part.best is not None
        )
        matched = {reason.field: reason.text for reason in ranking.reasons.get(model_id, ())}
        score = float(len(ranking.model_ids) - position)
        hits.append(SearchHit(model.id, model.name, score, matched, best_revisions))

    return hits, len(ranking.model_ids)
