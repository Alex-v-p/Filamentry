"""Lexical search (PostgreSQL, no AI) and the library's filters.

Every word of a query counts on its own (OR), and models that match more of the words, in more
telling places, rank higher.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Select, Text, and_, case, column, exists, func, or_, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session
from sqlalchemy.sql import literal

from filamentry.library.contracts import LibraryQuery, LibrarySort, SearchHit
from filamentry.library.files import MILLIMETRES
from filamentry.library.indexing import VISIBLE_TAG_STATES
from filamentry.library.models import (
    Collection,
    CollectionMember,
    FileFacts,
    Model,
    ModelFile,
    Part,
    PrintRecord,
    Revision,
    SearchWord,
    Tag,
)
from filamentry.library.standings import load_standings, revision_ref
from filamentry.library.text import fold, search_terms

# How telling a match in each field is.
FIELD_WEIGHTS = {
    "name": 10.0,
    "alias": 9.0,
    "tag": 6.0,
    "part": 5.0,
    "description": 3.0,
    "creator": 3.0,
    "material": 3.0,
    "revision notes": 2.5,
    "fit notes": 2.5,
    "notes": 2.5,
    "source": 2.0,
    "file": 2.0,
    "licence": 1.5,
    "printer": 1.5,
    "last print": 1.5,
    "revision": 1.0,
}
# Below this share of the best score a result is noise.
RELATIVE_CUTOFF = 0.15
# Fields where one exact word is worth showing even when the other words match nothing.
TELLING_FIELDS = ("name", "alias", "tag", "part")
# More words than this add nothing but time.
MAX_TERMS = 20


@dataclass
class Ranked:
    model_id: UUID
    score: float
    matched: dict[str, str] = field(default_factory=dict)


def _edit_distance(first: str, second: str) -> int:
    """Changed, added, removed or swapped letters between two words."""
    previous_row: list[int] = []
    row = list(range(len(second) + 1))

    for i, letter in enumerate(first, start=1):
        next_row = [i]

        for j, other in enumerate(second, start=1):
            cost = min(row[j] + 1, next_row[j - 1] + 1, row[j - 1] + (letter != other))
            swapped = i > 1 and j > 1 and letter == second[j - 2] and first[i - 2] == other

            if swapped:
                cost = min(cost, previous_row[j - 2] + 1)

            next_row.append(cost)

        previous_row, row = row, next_row

    return row[-1]


def match_quality(term: str, word: str) -> float:
    """1 for the word itself, less for a part of it or a typo, 0 for no match."""
    if term == word:
        return 1.0

    # A size or count is only right when it is exactly that number.
    if term.isdigit() or word.isdigit():
        return 0.0

    if len(term) >= 3 and word.startswith(term):
        return 0.8

    # Plurals: "cables" finds "cable".
    if len(word) >= 4 and term.startswith(word) and len(term) - len(word) <= 2:
        return 0.8

    # Dutch compounds: "doorvoer" finds "muurdoorvoer".
    if len(term) >= 5 and term in word:
        return 0.6

    allowed_typos = 2 if len(term) >= 8 else 1 if len(term) >= 4 else 0

    if allowed_typos and _edit_distance(term, word) <= allowed_typos:
        return 0.5

    return 0.0


def _matching_words(
    session: Session, terms: Sequence[str], among: Select[Any]
) -> dict[str, list[tuple[str, float]]]:
    """For each indexed word that matches: the terms it matches and how well.

    Every distinct word is judged once, however many models use it.
    """
    vocabulary = select(SearchWord.word).where(SearchWord.model_id.in_(among)).distinct().cte()
    term = column("term", Text)
    wanted = func.unnest(literal(list(terms), ARRAY(Text))).table_valued(term).render_derived()
    # A generous first cut in the database; match_quality decides what really counts.
    candidates = select(vocabulary.c.word, wanted.c.term).join(
        wanted,
        or_(
            vocabulary.c.word.contains(wanted.c.term),
            wanted.c.term.contains(vocabulary.c.word),
            func.similarity(vocabulary.c.word, wanted.c.term) > 0.2,
        ),
    )
    matches: dict[str, list[tuple[str, float]]] = defaultdict(list)

    for word, found_term in session.execute(candidates):
        quality = match_quality(found_term, word)

        if quality:
            matches[word].append((found_term, quality))

    return matches


def lexical_ranking(session: Session, text: str, among: Select[Any]) -> list[Ranked]:
    """Models among the given IDs that match the text, best first.

    A later semantic ranking (L8) appends its own finds after this list; it never reorders it.
    """
    terms = search_terms(text)[:MAX_TERMS]

    if not terms:
        return []

    matches = _matching_words(session, terms, among)
    rows = select(SearchWord.model_id, SearchWord.field, SearchWord.value, SearchWord.word).where(
        # Filtered first, so a hidden strong match cannot push visible ones below the cut-off.
        SearchWord.model_id.in_(among),
        SearchWord.word.in_(list(matches)),
    )
    best: dict[UUID, dict[str, float]] = defaultdict(dict)
    evidence: dict[UUID, dict[str, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
    told_exactly: set[UUID] = set()

    for model_id, field_name, value, word in session.execute(rows):
        for found_term, quality in matches[word]:
            score = quality * FIELD_WEIGHTS[field_name]
            best[model_id][found_term] = max(score, best[model_id].get(found_term, 0.0))
            texts = evidence[model_id][field_name]
            texts[value] = texts.get(value, 0.0) + score

            if quality == 1.0 and field_name in TELLING_FIELDS:
                told_exactly.add(model_id)

    # With three or more words, one stray word in common is not a find.
    needed = 2 if len(terms) >= 3 else 1
    found = [model_id for model_id, scores in best.items() if len(scores) >= needed]
    # Unless nothing else is left: then one exact name, tag or part is better than silence.
    found = found or list(told_exactly)
    ranked = [
        Ranked(
            model_id=model_id,
            score=sum(best[model_id].values()) * len(best[model_id]) / len(terms),
            matched={
                field_name: "; ".join(sorted(texts, key=lambda item: (-texts[item], item))[:3])
                for field_name, texts in evidence[model_id].items()
            },
        )
        for model_id in found
    ]
    ranked.sort(key=lambda item: (-item.score, item.model_id))

    if not ranked:
        return []

    return [item for item in ranked if item.score >= ranked[0].score * RELATIVE_CUTOFF]


def _has_print(*conditions: ColumnElement[bool]) -> ColumnElement[bool]:
    return exists(
        select(PrintRecord.id)
        .join(Revision, Revision.id == PrintRecord.revision_id)
        .join(Part, Part.id == Revision.part_id)
        .where(Part.model_id == Model.id, PrintRecord.simulated.is_(False), *conditions)
    )


def last_outcome_column() -> ColumnElement[str]:
    return (
        select(PrintRecord.outcome)
        .join(Revision, Revision.id == PrintRecord.revision_id)
        .join(Part, Part.id == Revision.part_id)
        .where(Part.model_id == Model.id, PrintRecord.simulated.is_(False))
        .order_by(PrintRecord.finished_at.desc().nulls_last(), PrintRecord.id.desc())
        .limit(1)
        .correlate(Model)
        .scalar_subquery()
    )


def _longest_side_mm() -> ColumnElement[object]:
    """Null when no file of the model has a size in a known unit."""
    scale = case(
        *[(FileFacts.unit == unit, factor) for unit, factor in MILLIMETRES.items()], else_=None
    )
    longest = func.greatest(FileFacts.size_x, FileFacts.size_y, FileFacts.size_z)

    return (
        select(func.max(longest * scale))
        .join(ModelFile, ModelFile.stored_file_id == FileFacts.stored_file_id)
        .where(ModelFile.model_id == Model.id)
        .correlate(Model)
        .scalar_subquery()
    )


def filtered_model_ids(query: LibraryQuery) -> Select[Any]:
    """Every filter of the query except the text. Filters combine with AND."""
    conditions: list[ColumnElement[bool]] = []

    if query.archived_only:
        conditions.append(Model.archived_at.is_not(None))
    elif not query.include_archived:
        conditions.append(Model.archived_at.is_(None))

    if query.favourites_only:
        conditions.append(Model.favourited_at.is_not(None))

    if query.recent_only:
        conditions.append(Model.last_opened_at.is_not(None))

    if query.creator:
        conditions.append(func.lower(Model.creator) == query.creator.lower())

    for tag in query.tags:
        conditions.append(
            exists().where(
                Tag.model_id == Model.id,
                Tag.key == fold(tag),
                Tag.state.in_(VISIBLE_TAG_STATES),
            )
        )

    if query.collection:
        conditions.append(
            exists(
                select(CollectionMember.model_id)
                .join(Collection, Collection.id == CollectionMember.collection_id)
                .where(
                    CollectionMember.model_id == Model.id,
                    Collection.key == fold(query.collection),
                )
            )
        )

    for column_, value in (
        (PrintRecord.material, query.material),
        (PrintRecord.colour_name, query.colour_name),
        (PrintRecord.printer_name, query.printer_name),
    ):
        if value:
            conditions.append(_has_print(func.lower(column_) == value.lower()))

    if query.fit:
        conditions.append(
            exists(
                select(Revision.id)
                .join(Part, Part.id == Revision.part_id)
                .where(
                    Part.model_id == Model.id,
                    Part.archived_at.is_(None),
                    Revision.archived_at.is_(None),
                    Revision.fit == query.fit,
                )
            )
        )

    if query.last_outcome:
        conditions.append(last_outcome_column() == query.last_outcome)

    if query.min_size_mm is not None:
        conditions.append(_longest_side_mm() >= query.min_size_mm)

    if query.max_size_mm is not None:
        conditions.append(_longest_side_mm() <= query.max_size_mm)

    return select(Model.id).where(and_(True, *conditions))


def matching(session: Session, query: LibraryQuery) -> list[Ranked]:
    """All models that pass the text and the filters, in the asked order."""
    has_text = bool(query.text and query.text.strip())
    sort = query.sort or (LibrarySort.RELEVANCE if has_text else LibrarySort.RECENT)
    orders = {
        LibrarySort.RELEVANCE: (Model.last_opened_at.desc().nulls_last(), Model.created_at.desc()),
        LibrarySort.RECENT: (Model.last_opened_at.desc().nulls_last(), Model.created_at.desc()),
        LibrarySort.ADDED: (Model.created_at.desc(),),
        LibrarySort.UPDATED: (Model.updated_at.desc(),),
        LibrarySort.NAME: (func.lower(Model.name),),
    }
    allowed: Sequence[UUID] = session.scalars(
        filtered_model_ids(query).order_by(*orders[sort], Model.id)
    ).all()

    if not has_text:
        return [Ranked(model_id, 0.0) for model_id in allowed]

    ranked = lexical_ranking(session, query.text or "", filtered_model_ids(query))

    if sort is LibrarySort.RELEVANCE:
        return ranked

    found = {item.model_id: item for item in ranked}

    return [found[model_id] for model_id in allowed if model_id in found]


def search(
    session: Session, query: LibraryQuery, *, limit: int = 50, offset: int = 0
) -> tuple[list[SearchHit], int]:
    """Best matches first, and the total. Works without AI."""
    ranked = matching(session, query)
    page = ranked[offset : offset + limit]
    ids = [item.model_id for item in page]
    models = {model.id: model for model in session.scalars(select(Model).where(Model.id.in_(ids)))}
    standings = load_standings(session, ids)
    hits = []

    for item in page:
        model = models[item.model_id]
        best_revisions = tuple(
            revision_ref(model, part.part, part.best.revision)
            for part in standings.get(model.id, [])
            if part.best is not None
        )
        hits.append(SearchHit(model.id, model.name, item.score, item.matched, best_revisions))

    return hits, len(ranked)
