"""Which words of a search a model has, without any AI (D1, "Search")."""

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.library.contracts import Correction, Reason, TextRange
from filamentry.library.models import Model, SearchWord
from filamentry.library.text import search_terms, words_at

# Strongest first. The first match found is the reason shown.
FIELDS = (
    "name",
    "alias",
    "part",
    "tag",
    "material",
    "notes",
    "file",
    "creator",
    "source",
    "licence",
)
# A mistyped word is compared with the words in these.
_CORRECTED_FROM = ("name", "alias", "tag", "part")

# More words than this add nothing but time.
MAX_TERMS = 20

_REASONS = 2

# English -s, -es, -ing, -ed and Dutch -s, -en, -je, -jes.
_ENDINGS = ("s", "es", "ing", "ed", "en", "je", "jes")
_SHORTEST_WITH_ENDING = 5
_SHORTEST_STEM = 3
_SHORTEST_INSIDE = 4


# --- One word against another -------------------------------------------------------------------


def _forms(word: str) -> set[str]:
    """The word, and what is left without each ending it may have."""
    if len(word) < _SHORTEST_WITH_ENDING or word.isdigit():
        return {word}

    stems = {word.removesuffix(ending) for ending in _ENDINGS}

    return {word, *(stem for stem in stems if len(stem) >= _SHORTEST_STEM)}


def is_match(term: str, word: str) -> bool:
    """Whether a typed word finds this one. Both are folded."""
    if term == word:
        return True

    # A size or count is only right when it is exactly that number.
    if term.isdigit() or word.isdigit():
        return False

    if word.startswith(term):
        return True

    forms = _forms(term)

    if not forms.isdisjoint(_forms(word)):
        return True

    # Compounds: "kabel" finds "netwerkkabel".
    return any(len(form) >= _SHORTEST_INSIDE and form in word for form in forms)


def edit_distance(first: str, second: str) -> int:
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


def corrected(term: str, vocabulary: Collection[str]) -> str | None:
    """The word that was probably meant, or None. Short words are never corrected."""
    if len(term) < 4 or term.isdigit():
        return None

    allowed = 2 if len(term) >= 8 else 1
    near = [
        (distance, word)
        for word in vocabulary
        if abs(len(word) - len(term)) <= allowed
        and not word.isdigit()
        and (distance := edit_distance(term, word)) <= allowed
    ]

    return min(near)[1] if near else None


# --- The words of a search in the library -------------------------------------------------------


@dataclass(frozen=True)
class Match:
    """What one model has of the words."""

    found: int  # how many of the words
    strongest: int  # position in ``FIELDS``
    reasons: tuple[Reason, ...]
    fields: frozenset[str]


@dataclass(frozen=True)
class Matches:
    terms: tuple[str, ...]
    by_model: Mapping[UUID, Match]
    corrections: tuple[Correction, ...] = ()


@dataclass(frozen=True)
class _Text:
    field: str
    value: str
    part_id: UUID | None


def match_library(
    session: Session,
    text: str,
    *,
    exact: bool,
    archived: bool | None = False,
    fields: Sequence[str] = FIELDS,
) -> Matches:
    """Every model with at least one of the words. ``archived`` None: archived ones as well.

    Filters come later, because whether a word finds nothing at all doesn't depend on them.
    """
    terms = search_terms(text)[:MAX_TERMS]
    in_scope = select(Model.id)

    if archived is not None:
        in_scope = in_scope.where(
            Model.archived_at.is_not(None) if archived else Model.archived_at.is_(None)
        )

    vocabulary: dict[str, set[str]] = defaultdict(set)

    for word, field in session.execute(
        select(SearchWord.word, SearchWord.field)
        .where(SearchWord.model_id.in_(in_scope), SearchWord.field.in_(fields))
        .distinct()
    ):
        vocabulary[word].add(field)

    corrections = []
    found_by: dict[str, set[str]] = {}

    for term in terms:
        found = {word for word in vocabulary if is_match(term, word)}

        if not found and not exact:
            known = [
                word
                for word, fields in vocabulary.items()
                if not fields.isdisjoint(_CORRECTED_FROM)
            ]
            meant = corrected(term, known)

            if meant is not None:
                corrections.append(Correction(term, meant))
                found = {word for word in vocabulary if is_match(meant, word)}

        found_by[term] = found

    terms_of: dict[str, set[str]] = defaultdict(set)

    for term, found in found_by.items():
        for word in found:
            terms_of[word].add(term)

    texts: dict[UUID, dict[_Text, set[str]]] = defaultdict(lambda: defaultdict(set))
    rows = session.execute(
        select(
            SearchWord.model_id,
            SearchWord.field,
            SearchWord.value,
            SearchWord.part_id,
            SearchWord.word,
        ).where(
            SearchWord.model_id.in_(in_scope),
            SearchWord.field.in_(fields),
            SearchWord.word.in_(list(terms_of)),
        )
    )

    for model_id, field, value, part_id, word in rows:
        texts[model_id][_Text(field, value, part_id)].add(word)

    return Matches(
        terms=tuple(terms),
        by_model={model_id: _match(found, terms_of) for model_id, found in texts.items()},
        corrections=tuple(corrections),
    )


def _match(
    texts: Mapping[_Text, Collection[str]], terms_of: Mapping[str, Collection[str]]
) -> Match:
    def terms_in(text: _Text) -> set[str]:
        return {term for word in texts[text] for term in terms_of[word]}

    strongest_first = sorted(
        texts,
        key=lambda text: (FIELDS.index(text.field), -len(terms_in(text)), text.value),
    )
    reasons: list[Reason] = []
    explained: set[str] = set()

    for text in strongest_first:
        new = terms_in(text) - explained

        if new and len(reasons) < _REASONS:
            reasons.append(
                Reason(text.field, text.value, ranges_of(text.value, texts[text]), text.part_id)
            )

        explained |= new

    return Match(
        found=len(explained),
        strongest=FIELDS.index(strongest_first[0].field),
        reasons=tuple(reasons),
        fields=frozenset(text.field for text in texts),
    )


def ranges_of(text: str, found: Iterable[str]) -> tuple[TextRange, ...]:
    """Where these folded words stand in the text."""
    wanted = set(found)
    places = [(one.start, one.end) for one in words_at(text) if one.word in wanted]

    return tuple(TextRange(start, end) for start, end in dict.fromkeys(places))


def words_found(text: str, terms: Sequence[str]) -> dict[str, set[str]]:
    """For each term the words of this text that it finds."""
    in_text = {one.word for one in words_at(text)}

    return {term: {word for word in in_text if is_match(term, word)} for term in terms}
