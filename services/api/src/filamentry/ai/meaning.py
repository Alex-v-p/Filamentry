"""Search by meaning: keeps the texts of the library compared, and finds the models close to a
question (D8, "Search by meaning").

The word search never waits for this and nothing here changes it. The words that were typed are
sent to the provider and kept nowhere.
"""

import hashlib
import logging
import time
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import cast
from uuid import UUID

import numpy as np
from numpy.typing import NDArray
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import runs, sample_scope, service, turns
from filamentry.ai.contracts import Feature, MeaningField, ProviderKind
from filamentry.ai.meaning_models import MeaningText
from filamentry.ai.providers.base import (
    AiError,
    AiProvider,
    NotConfigured,
    Refused,
    TimedOut,
    Unreachable,
)
from filamentry.ai.schemas_meaning import CloseModel, MeaningReason, MeaningResults, MeaningState
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ServiceUnavailableError
from filamentry.core.ids import new_id
from filamentry.library import service as library
from filamentry.library.contracts import LibraryQuery

# Until ``library.service`` offers it, see the module of that name.
from filamentry.library.meaning_texts import (
    MeaningSource,
    last_changes,
    meaning_texts,
    question_words,
)

logger = logging.getLogger(__name__)

MAX_RESULTS = 6
SEARCH_LIMIT_S = 5.0


@dataclass(frozen=True)
class Limits:
    # A pair of words that is less close than this is no reason.
    lowest_score: float
    # The first model is clearly the closest when the second is at least this far behind.
    clear_lead: float


# ASSUMPTION(meaning-limit): no real embedding model was tried. Every model spreads its numbers
# differently; ``python -m filamentry.ai.meaning_check`` says which limit suits the owner's.
NODE_LIMITS = Limits(lowest_score=0.65, clear_lead=0.08)
SAMPLE_LIMITS = Limits(lowest_score=0.45, clear_lead=0.1)

# Words of the question that are compared as one group.
LONGEST_GROUP = 3
_MOST_WORDS = 20

# One round of the background job. A changed model is compared first, so it is done within a minute.
ROUND_S = 20.0
_BATCH = 64
_CALL_LIMIT_S = 30
_TURN_WAIT_S = 5.0

# The node itself: the next model would fail in the same way.
_NODE_ERRORS = (Unreachable, Refused, NotConfigured, TimedOut)
# Which of two equally close texts is the reason: the one the owner sees first.
_FIELD_ORDER = tuple(MeaningField)

type Vector = NDArray[np.float32]
type Key = tuple[UUID, str, str]  # model, field, hash of the text


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _key(source: MeaningSource) -> Key:
    return source.model_id, source.field, _hash(source.text)


def _provider(session: Session) -> AiProvider:
    """The provider, or a ``ServiceUnavailableError``, also with "Search by meaning" off."""
    return service.provider_for(session, cast(Feature, runs.COMPARING))


def _is_sample(provider: AiProvider) -> bool:
    return provider.kind == ProviderKind.FAKE


def _in_scope(
    session: Session, provider: AiProvider, texts: Sequence[MeaningSource]
) -> list[MeaningSource]:
    """The sample AI only gets the sample models."""
    covered = sample_scope.covered_models(session, provider, {one.model_id for one in texts})

    return [one for one in texts if one.model_id in covered]


# ── Keeping the texts compared ──────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class _Work:
    provider: AiProvider
    embedding_model: str
    timeout_s: int
    # Per model its texts that aren't compared: the models compared before go first, and within
    # both halves the one that was changed last.
    models: list[list[MeaningSource]]


def compare(factory: sessionmaker[Session]) -> None:
    """One round: forgets the texts that are gone, and compares new and changed ones. It gives way
    after every model. With AI or this part of it off, nothing leaves."""
    with unit_of_work(factory) as session:
        work = _waiting_work(session)

    if work is None:
        return

    ends_at = time.monotonic() + ROUND_S

    for texts in work.models:
        if time.monotonic() >= ends_at or not _compare_model(factory, work, texts):
            return


def _waiting_work(session: Session) -> _Work | None:
    texts = meaning_texts(session)
    # Asked before the old texts are forgotten: a changed model may have no other row.
    compared_before = set(session.scalars(select(MeaningText.model_id).distinct()))
    _forget_gone(session, {_key(one) for one in texts})

    try:
        provider = _provider(session)
    except ServiceUnavailableError:
        return None

    embedding_model = provider.embedding_model_name()

    if embedding_model is None:
        return None

    compared = select(MeaningText.model_id, MeaningText.field, MeaningText.text_sha256).where(
        MeaningText.embedding_model == embedding_model, MeaningText.vector.is_not(None)
    )
    stored: set[Key] = {
        (model_id, field, sha256) for model_id, field, sha256 in session.execute(compared)
    }
    waiting: dict[UUID, list[MeaningSource]] = defaultdict(list)

    for source in _in_scope(session, provider, texts):
        if _key(source) not in stored:
            waiting[source.model_id].append(source)

    # A model that was compared before has changed: it goes before those never compared. A model
    # without a row may have been changed too, so the last change decides among equals.
    changed_at = last_changes(session)
    ordered = sorted(
        waiting,
        key=lambda model_id: (model_id in compared_before, changed_at[model_id]),
        reverse=True,
    )

    return _Work(
        provider,
        embedding_model,
        min(service.controls(session).run_timeout_s, _CALL_LIMIT_S),
        [waiting[model_id] for model_id in ordered],
    )


def _forget_gone(session: Session, wanted: set[Key]) -> None:
    """Texts that were changed or removed, and those of models that are archived or deleted."""
    rows = session.execute(
        select(MeaningText.id, MeaningText.model_id, MeaningText.field, MeaningText.text_sha256)
    )
    gone = [row_id for row_id, *key in rows if tuple(key) not in wanted]

    if gone:
        session.execute(delete(MeaningText).where(MeaningText.id.in_(gone)))


def _compare_model(factory: sessionmaker[Session], work: _Work, texts: list[MeaningSource]) -> bool:
    """False: stop this round."""
    try:
        for start in range(0, len(texts), _BATCH):
            batch = texts[start : start + _BATCH]

            with turns.turn(
                turns.Queue.BACKGROUND, until=utc_now() + timedelta(seconds=_TURN_WAIT_S)
            ):
                # The turn can be a while coming, and the owner may have switched it off.
                with unit_of_work(factory) as session:
                    _provider(session)

                vectors = work.provider.embeddings(
                    [one.text for one in batch],
                    timeout_s=work.timeout_s,
                    checkpoint=lambda: None,
                )

            with unit_of_work(factory) as session:
                _store(session, work.embedding_model, batch, vectors)
    except turns.NoTurnError, ServiceUnavailableError:
        return False
    except AiError as error:
        logger.warning("A model wasn't compared for search by meaning (%s)", error.code)

        with unit_of_work(factory) as session:
            service.note_failure(session, error)

        return not isinstance(error, _NODE_ERRORS)

    return True


def _store(
    session: Session,
    embedding_model: str,
    texts: Sequence[MeaningSource],
    vectors: Sequence[Sequence[float]],
) -> None:
    now = utc_now()

    for source, vector in zip(texts, vectors, strict=True):
        model_id, field, sha256 = _key(source)
        compared = {
            "embedding_model": embedding_model,
            "vector": np.asarray(vector, dtype="<f4").tobytes(),
            "compared_at": now,
        }
        session.execute(
            insert(MeaningText)
            .values(
                id=new_id(),
                created_at=now,
                model_id=model_id,
                field=field,
                text=source.text,
                text_sha256=sha256,
                **compared,
            )
            .on_conflict_do_update(
                index_elements=["model_id", "field", "text_sha256"], set_=compared
            )
        )


# ── Searching ───────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class _Compared:
    """What there is to compare a question with, read before the node is asked."""

    provider: AiProvider
    texts: list[MeaningSource]
    vectors: list[Vector]
    models_ready: int
    models_total: int

    def results(
        self,
        state: MeaningState | None = None,
        items: Sequence[CloseModel] = (),
        clear: bool = False,
    ) -> MeaningResults:
        building = self.models_ready < self.models_total

        return MeaningResults(
            state=state or (MeaningState.BUILDING if building else MeaningState.READY),
            items=list(items),
            is_first_clearly_closest=clear,
            models_ready=self.models_ready,
            models_total=self.models_total,
        )


def _without(state: MeaningState) -> MeaningResults:
    return MeaningResults(
        state=state, items=[], is_first_clearly_closest=False, models_ready=0, models_total=0
    )


def word_groups(question: str) -> list[str]:
    """Every run of up to three words of the question, in their order, without words like "the"."""
    words = question_words(question)[:_MOST_WORDS]

    return [
        " ".join(words[start : start + size])
        for size in range(1, LONGEST_GROUP + 1)
        for start in range(len(words) - size + 1)
    ]


def find(question: str) -> MeaningResults:
    """At most 6 models that the word search doesn't show, each with the pair of words that is its
    reason. Within 5 seconds, waiting for a turn included."""
    until = utc_now() + timedelta(seconds=SEARCH_LIMIT_S)

    with unit_of_work() as session:
        try:
            provider = _provider(session)
        except ServiceUnavailableError as error:
            return _without(_state_for(error.code))

        embedding_model = provider.embedding_model_name()

        if embedding_model is None:
            return _without(MeaningState.NOT_SET_UP)

        compared = _read_compared(session, provider, embedding_model)

    groups = word_groups(question)

    if not groups or not compared.texts:
        return compared.results()

    def stop_when_late() -> None:
        if utc_now() >= until:
            raise TimedOut("The AI server took too long.")

    try:
        with turns.turn(turns.Queue.QUESTIONS, until=until):
            asked = provider.embeddings(
                groups,
                timeout_s=max((until - utc_now()).total_seconds(), 0.1),
                checkpoint=stop_when_late,
            )
    except turns.NoTurnError:
        return compared.results(MeaningState.NO_ANSWER)
    except NotConfigured:
        return compared.results(MeaningState.NOT_SET_UP)
    except AiError as error:
        with unit_of_work() as session:
            service.note_failure(session, error)

        return compared.results(MeaningState.NO_ANSWER)

    with unit_of_work() as session:
        return _closest(session, compared, question, groups, asked)


def _state_for(code: str | None) -> MeaningState:
    if code == "ai_switched_off":
        return MeaningState.OFF

    if code == NotConfigured.code:
        return MeaningState.NOT_SET_UP

    return MeaningState.NO_ANSWER


def _read_compared(session: Session, provider: AiProvider, embedding_model: str) -> _Compared:
    """Only texts as they are now, compared by this embedding model: a removed tag is no reason,
    and vectors of another model are never compared with these."""
    current = {_key(one): one for one in _in_scope(session, provider, meaning_texts(session))}
    rows = session.execute(
        select(
            MeaningText.model_id, MeaningText.field, MeaningText.text_sha256, MeaningText.vector
        ).where(MeaningText.embedding_model == embedding_model, MeaningText.vector.is_not(None))
    )
    texts: list[MeaningSource] = []
    vectors: list[Vector] = []
    stored: set[Key] = set()

    for model_id, field, sha256, vector in rows:
        key = (model_id, field, sha256)

        if key in current and vector is not None:
            stored.add(key)
            texts.append(current[key])
            vectors.append(np.frombuffer(vector, dtype="<f4"))

    models = {one.model_id for one in current.values()}
    unfinished = {key[0] for key in current if key not in stored}

    return _Compared(provider, texts, vectors, len(models - unfinished), len(models))


def _unit(vectors: Sequence[Sequence[float] | Vector]) -> Vector:
    matrix = np.asarray(vectors, dtype=np.float32)
    lengths = np.linalg.norm(matrix, axis=1, keepdims=True)

    return cast(Vector, matrix / np.where(lengths == 0, 1, lengths))


@dataclass(frozen=True)
class _Pair:
    score: float
    group: int  # position in the groups: single words come first
    text: MeaningSource


def _best_pairs(compared: _Compared, asked: Sequence[Sequence[float]]) -> dict[UUID, _Pair]:
    """Per model its closest pair of a group of words and a text."""
    length = len(asked[0])
    usable = [index for index, vector in enumerate(compared.vectors) if len(vector) == length]

    if not usable:
        return {}

    scores = _unit([compared.vectors[index] for index in usable]) @ _unit(asked).T
    best: dict[UUID, tuple[tuple[float, int, int], _Pair]] = {}

    for row, index in zip(scores, usable, strict=True):
        text = compared.texts[index]
        # Rounded, so that equally close pairs are told apart by their order, not by noise.
        rounded = np.round(row, 5)
        group = int(rounded.argmax())
        score = float(rounded[group])
        rank = (-score, group, _FIELD_ORDER.index(MeaningField(text.field)))

        if text.model_id not in best or rank < best[text.model_id][0]:
            best[text.model_id] = (rank, _Pair(score, group, text))

    return {model_id: pair for model_id, (_, pair) in best.items()}


def _closest(
    session: Session,
    compared: _Compared,
    question: str,
    groups: Sequence[str],
    asked: Sequence[Sequence[float]],
) -> MeaningResults:
    limits = SAMPLE_LIMITS if _is_sample(compared.provider) else NODE_LIMITS
    shown = set(library.ranked_models(session, LibraryQuery(text=question)).model_ids)
    close = {
        model_id: pair
        for model_id, pair in _best_pairs(compared, asked).items()
        if pair.score >= limits.lowest_score and model_id not in shown
    }
    models = {
        one.id: one
        for one in library.model_summaries(session, list(close))
        if one.archived_at is None
    }
    ordered = sorted(models, key=lambda model_id: (-close[model_id].score, models[model_id].name))
    items = [
        CloseModel(
            model_id=model_id,
            name=models[model_id].name,
            reason=MeaningReason(
                word=groups[close[model_id].group],
                field=MeaningField(close[model_id].text.field),
                text=close[model_id].text.text,
            ),
            sample=_is_sample(compared.provider),
        )
        for model_id in ordered[:MAX_RESULTS]
    ]
    is_clear = bool(items) and (
        len(ordered) == 1 or close[ordered[0]].score - close[ordered[1]].score >= limits.clear_lead
    )

    return compared.results(items=items, clear=is_clear)
