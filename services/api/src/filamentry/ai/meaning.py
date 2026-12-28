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
from datetime import datetime, timedelta
from typing import Any, cast
from uuid import UUID

import numpy as np
from numpy.typing import NDArray
from sqlalchemy import delete, exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import runs, sample_scope, service, turns
from filamentry.ai.contracts import (
    Feature,
    MeaningField,
    ProviderKind,
    RunItemState,
    RunStarter,
    RunStatus,
)
from filamentry.ai.meaning_models import MeaningText
from filamentry.ai.models import Run, RunItem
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
from filamentry.core.jobs import JobCancelled, JobContext, JobGivesWay, change_job_kind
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

EDIT_JOB = "ai.meaning.edited"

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

# Give other background jobs a turn after this much work.
_WORK_SLICE_S = 20.0
_BATCH = 64
_CALL_LIMIT_S = 30
_TURN_WAIT_S = 5.0

_STOP_ERRORS = (TimedOut, Unreachable, Refused, NotConfigured)
_REJECTION_LIMIT = 3
_REJECTION_BACKOFF = timedelta(minutes=2)
_REJECTION_CODE = "ai_meaning_rejected"
_MODEL_UNAVAILABLE = "model_unavailable"
_TEST_FAILED = "ai_test_failed"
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
    return service.provider_for(session, Feature.MEANING)


def _is_sample(provider: AiProvider) -> bool:
    return provider.kind == ProviderKind.FAKE


def _in_scope(
    session: Session, provider: AiProvider, texts: Sequence[MeaningSource]
) -> list[MeaningSource]:
    """The sample AI only gets the sample models."""
    covered = sample_scope.covered_models(session, provider, {one.model_id for one in texts})

    return [one for one in texts if one.model_id in covered]


# ── Keeping the texts compared ──────────────────────────────────────────────────────────────────
def compare(factory: sessionmaker[Session]) -> None:
    """Queue one comparison when the index has work. The controls lock serializes scheduling."""
    with unit_of_work(factory) as session:
        service.controls(session, lock=True)

        active = runs.open_comparison(session)

        backoff = exists().where(
            Run.feature == Feature.MEANING,
            Run.error_code == _REJECTION_CODE,
            Run.finished_at > utc_now() - _REJECTION_BACKOFF,
        )

        # Clean up removed texts even when calls are disabled or backed off.
        texts, compared_before = _current_sources(session)

        if session.scalar(select(backoff)):
            return

        try:
            provider = _provider(session)
        except ServiceUnavailableError:
            return

        embedding_model = provider.embedding_model_name()

        if embedding_model is None:
            return

        waiting = _waiting_work(session, provider, embedding_model, texts, compared_before)

        if waiting and active is None:
            active = runs.create(
                session,
                Feature.MEANING,
                request={},
                model_ids=list(waiting),
                started_by=RunStarter.APP,
            )

        if active is not None and active.job_id is not None and waiting.keys() & compared_before:
            change_job_kind(session, active.job_id, EDIT_JOB)


def _current_sources(session: Session) -> tuple[list[MeaningSource], set[UUID]]:
    texts = meaning_texts(session)
    # Asked before the old texts are forgotten: a changed model may have no other row.
    compared_before = set(
        session.scalars(
            select(MeaningText.model_id).where(MeaningText.vector.is_not(None)).distinct()
        )
    )
    # A previous round may have removed every old text of a model before its replacement ran.
    compared_before.update(
        session.scalars(
            select(RunItem.model_id)
            .join(Run)
            .where(Run.feature == Feature.MEANING, RunItem.state == RunItemState.DONE)
            .distinct()
        )
    )
    _forget_gone(session, {_key(one) for one in texts})

    return texts, compared_before


def _waiting_work(
    session: Session,
    provider: AiProvider,
    embedding_model: str,
    texts: Sequence[MeaningSource],
    compared_before: set[UUID],
) -> dict[UUID, list[MeaningSource]]:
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

    if not waiting:
        return {}

    changed_at = last_changes(session)
    timeouts = (
        select(RunItem.model_id, func.max(RunItem.finished_at))
        .join(Run, Run.id == RunItem.run_id)
        .where(
            Run.feature == Feature.MEANING,
            Run.model_name == embedding_model,
            RunItem.model_id.in_(waiting),
            RunItem.reason == TimedOut.code,
            RunItem.finished_at.is_not(None),
        )
        .group_by(RunItem.model_id)
    )
    timed_out = {
        model_id: finished
        for model_id, finished in session.execute(timeouts)
        if finished is not None and model_id in changed_at and finished >= changed_at[model_id]
    }
    live = waiting.keys() & changed_at.keys()
    # Changed models go first. A model that timed out on a single text goes behind the others.
    first = sorted(
        live - timed_out.keys(),
        key=lambda model_id: (model_id in compared_before, changed_at[model_id], model_id),
        reverse=True,
    )
    last = sorted(timed_out, key=lambda model_id: (timed_out[model_id], model_id))

    return {model_id: waiting[model_id] for model_id in [*first, *last]}


def _forget_gone(session: Session, wanted: set[Key]) -> None:
    """Texts that were changed or removed, and those of models that are archived or deleted."""
    rows = session.execute(
        select(MeaningText.id, MeaningText.model_id, MeaningText.field, MeaningText.text_sha256)
    )
    gone = [row_id for row_id, *key in rows if tuple(key) not in wanted]

    if gone:
        session.execute(delete(MeaningText).where(MeaningText.id.in_(gone)))


def _pending_items(
    session: Session,
    run: Run,
    waiting: dict[UUID, list[MeaningSource]],
    compared_before: set[UUID],
) -> list[tuple[UUID, UUID]]:
    """Fold in edits made since the run was queued before taking a never-compared model."""
    items = {item.model_id: item for item in runs.items_of(session, run.id)}
    position = max((item.position for item in items.values()), default=0)

    for model_id in waiting.keys() & compared_before:
        item = items.get(model_id)
        if item is None:
            position += 1
            item = RunItem(
                run_id=run.id, model_id=model_id, position=position, state=RunItemState.WAITING
            )
            session.add(item)
            items[model_id] = item
        elif item.state == RunItemState.DONE:
            item.state = RunItemState.WAITING
            item.started_at = None
            item.finished_at = None

    session.flush()
    ordered = [*waiting, *(model_id for model_id in items if model_id not in waiting)]

    return [
        (items[model_id].id, model_id)
        for model_id in ordered
        if model_id in items and items[model_id].state == RunItemState.WAITING
    ]


def execute_edits(job: JobContext, payload: dict[str, Any]) -> None:
    execute(job, payload, edited_first=True)


def execute(
    job: JobContext, payload: dict[str, Any], *, edited_first: bool = False
) -> None:
    run_id = UUID(payload["run_id"])

    with unit_of_work(job.session_factory) as session:
        started = runs.start(session, job, run_id)

        if started is None:
            return

        run, provider = started
        embedding_model = provider.embedding_model_name()

        if embedding_model is None:
            runs.finish(
                session,
                run,
                RunStatus.FAILED,
                error=NotConfigured("Search by meaning is not set up."),
            )
            return

        texts, compared_before = _current_sources(session)
        waiting = _waiting_work(session, provider, embedding_model, texts, compared_before)
        items = _pending_items(session, run, waiting, compared_before)
        edits = waiting.keys() & compared_before
        if edited_first:
            items.sort(key=lambda item: item[1] not in edits)

        without_work = [model_id for _, model_id in items if model_id not in waiting]
        already_compared = set()
        if without_work:
            already_compared = {
                model.id
                for model in library.model_summaries(session, without_work)
                if model.archived_at is None
            }
        timeout_s = min(service.controls(session).run_timeout_s, _CALL_LIMIT_S)
        expires_at = run.expires_at

    round_ends = time.monotonic() + _WORK_SLICE_S
    comparison = _Comparison(job, run_id, provider, embedding_model, timeout_s, expires_at)
    if edited_first:
        comparison.queue = turns.Queue.EDIT_COMPARISON
    failure: AiError | None = None

    for item_id, model_id in items:
        if edited_first and model_id not in edits:
            with unit_of_work(job.session_factory) as session:
                change_job_kind(
                    session, job.job_id, runs.JOB_KIND[Feature.MEANING], lease_token=job.lease_token
                )
            edited_first = False
            comparison.queue = turns.Queue.COMPARISON

        if failure is None and not edited_first and job.has_priority_work():
            raise JobGivesWay

        if expires_at is not None and utc_now() >= expires_at:
            failure = TimedOut("The comparison waited too long and was dropped.")
            break

        if time.monotonic() >= round_ends:
            if failure is None:
                raise JobGivesWay

            break

        if model_id not in waiting and model_id not in already_compared:
            if not runs.mark_item_not_done(job, run_id, item_id, _MODEL_UNAVAILABLE):
                return
            continue

        try:
            comparison.compare_model(waiting.get(model_id, []))
        except turns.NoTurnError:
            if expires_at is not None and utc_now() >= expires_at:
                failure = TimedOut("The comparison waited too long and was dropped.")
            elif failure is None:
                raise JobGivesWay from None

            break
        except AiError as error:
            if error.code in runs.STOP_DETAILS or error.code == _TEST_FAILED:
                _finish_comparison(job, run_id, error, cancelled=True)
                return

            failure = _comparison_error(error)

            if not runs.mark_item_not_done(job, run_id, item_id, failure.code):
                return

            if isinstance(error, _STOP_ERRORS):
                break

            comparison.rejections += 1
            if comparison.rejections >= _REJECTION_LIMIT:
                failure = runs._with_code(
                    "The AI server rejected several comparisons in a row. "
                    "Filamentry will wait before trying again.",
                    _REJECTION_CODE,
                )
                break
        else:
            if not runs.save_item(job, run_id, item_id, lambda _: None):
                return

    _finish_comparison(job, run_id, failure)


@dataclass
class _Comparison:
    job: JobContext
    run_id: UUID
    provider: AiProvider
    embedding_model: str
    timeout_s: int
    expires_at: datetime | None
    rejections: int = 0
    queue: turns.Queue = turns.Queue.COMPARISON

    def compare_model(self, texts: list[MeaningSource]) -> None:
        deadline = utc_now() + timedelta(seconds=self.timeout_s)
        if self.expires_at is not None:
            deadline = min(deadline, self.expires_at)

        start = 0
        size = _BATCH

        while start < len(texts):
            batch = texts[start : start + size]

            try:
                self._compare_batch(batch, deadline)
            except TimedOut:
                if len(batch) == 1:
                    raise

                size = max(1, len(batch) // 2)
            else:
                self.rejections = 0
                start += len(batch)

    def _compare_batch(self, batch: list[MeaningSource], deadline: datetime) -> None:
        def remaining() -> float:
            seconds = (deadline - utc_now()).total_seconds()
            if seconds <= 0:
                raise TimedOut("The AI server took too long to compare this model.")

            return seconds

        remaining()
        with turns.turn(
            self.queue,
            until=min(deadline, utc_now() + timedelta(seconds=_TURN_WAIT_S)),
            run_id=self.run_id,
            checkpoint=self.job.checkpoint,
        ):
            with unit_of_work(self.job.session_factory) as session:
                self._check_run(session)

            def checkpoint() -> None:
                self.job.checkpoint()
                remaining()

            # Keep part of the model's budget for a smaller request if this batch times out.
            timeout_s = remaining()
            if len(batch) > 1:
                timeout_s /= 2

            vectors = self.provider.embeddings(
                [one.text for one in batch],
                timeout_s=timeout_s,
                checkpoint=checkpoint,
            )

        checkpoint()

        with unit_of_work(self.job.session_factory) as session:
            self._check_run(session)
            _store(session, self.embedding_model, batch, vectors)

    def _check_run(self, session: Session) -> None:
        reason = runs.switched_off(session, self.run_id, self.provider)

        if runs.own_running(session, self.job, self.run_id) is None:
            raise JobCancelled

        if reason is not None:
            raise runs.stopped(reason)

        if service.failed_step(session, Feature.MEANING):
            raise runs._with_code(
                "The last connection test failed for search by meaning.", _TEST_FAILED
            )


def _comparison_error(error: AiError) -> AiError:
    # Provider details never become part of a comparison's history.
    if isinstance(error, TimedOut):
        return TimedOut("The AI server took too long to compare this model.")

    if isinstance(error, Unreachable):
        return Unreachable("The AI server is not reachable.")

    if isinstance(error, Refused):
        return Refused("The AI server address is not allowed.")

    if isinstance(error, NotConfigured):
        return NotConfigured("The embedding model is unavailable.")

    return runs._with_code("The AI server gave no usable comparison.", error.code)


def _finish_comparison(
    job: JobContext, run_id: UUID, error: AiError | None, *, cancelled: bool = False
) -> None:
    with unit_of_work(job.session_factory) as session:
        run = runs.own_running(session, job, run_id)

        if run is None:
            return

        if error is None:
            reasons = {
                item.reason
                for item in runs.items_of(session, run_id)
                if item.state != RunItemState.DONE
            }
            if reasons == {_MODEL_UNAVAILABLE}:
                error = runs._with_code(
                    "Some models were archived or deleted before comparison.", _MODEL_UNAVAILABLE
                )
            elif TimedOut.code in reasons:
                error = TimedOut("The AI server took too long to compare a model.")
            elif reasons:
                error = AiError("Some models could not be compared.")

        status = RunStatus.SUCCEEDED
        if cancelled:
            status = RunStatus.CANCELLED
        elif isinstance(error, TimedOut):
            status = RunStatus.TIMED_OUT
        elif error is not None:
            status = RunStatus.FAILED

        runs.finish(session, run, status, error=error)

        if error is not None and not cancelled:
            service.note_failure(session, error)

    if error is not None and not cancelled:
        logger.warning("A search by meaning comparison was incomplete (%s)", error.code)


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
    """Original spans of up to three meaningful words, including any words between them."""
    words = question_words(question)[:_MOST_WORDS]

    return [
        question[words[start].start : words[start + size - 1].end]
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

    def time_left() -> float:
        remaining = (until - utc_now()).total_seconds()

        if remaining <= 0:
            raise TimedOut("The AI server took too long.")

        return remaining

    def stop_when_late() -> None:
        time_left()

    try:
        with turns.turn(turns.Queue.QUESTIONS, until=until):
            with unit_of_work() as session:
                current_provider = _provider(session)

            if (
                current_provider.kind != provider.kind
                or current_provider.embedding_model_name() != embedding_model
            ):
                return compared.results(MeaningState.NO_ANSWER)

            asked = current_provider.embeddings(
                groups,
                timeout_s=time_left(),
                checkpoint=stop_when_late,
            )
            stop_when_late()
    except turns.NoTurnError:
        return compared.results(MeaningState.NO_ANSWER)
    except NotConfigured:
        return compared.results(MeaningState.NOT_SET_UP)
    except ServiceUnavailableError as error:
        return _without(_state_for(error.code))
    except AiError as error:
        with unit_of_work() as session:
            service.note_failure(session, _comparison_error(error))

        return compared.results(MeaningState.NO_ANSWER)

    with unit_of_work() as session:
        results = _closest(session, compared, question, groups, asked)

    if utc_now() >= until:
        return compared.results(MeaningState.NO_ANSWER)

    return results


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
