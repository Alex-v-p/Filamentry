"""Which model may this print be? (D6, "Which model is this?")

Only facts: per plate whether the name, the colours, the time and the file match, differ or are
unknown. The owner chooses; nothing here links a print.
"""

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import PurePosixPath
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.plan_port import plan
from filamentry.imports import service as imports
from filamentry.imports.contracts import PlateQuery, PlateRequirement
from filamentry.library import service as library
from filamentry.library.schemas_browse import ModelSummary
from filamentry.printer import attempts, print_kind
from filamentry.printer.contents import used_channels
from filamentry.printer.contracts import AttemptState, StartKnown
from filamentry.printer.fact_schemas import CandidateFact, ModelCandidate, ModelCandidates
from filamentry.printer.models import Attempt, Job
from filamentry.printer.print_list import picture_of_model
from filamentry.printer.results import outcome_of
from filamentry.spools import service as spools

_AT_MOST = 3
# A candidate needs this many facts that match.
_NEEDED = 2

_TIME_WITHIN = 0.05

# Shorter words ("two", "the") say nothing about a model.
_WORD = re.compile(r"[^\W\d_]{4,}")
_FILE_SUFFIXES = (".gcode.3mf", ".3mf", ".gcode", ".stl")

# A material and the name of a colour, both without capitals.
type _Filament = tuple[str, str]

_LONG_AGO = datetime.min.replace(tzinfo=UTC)


@dataclass(frozen=True)
class _Print:
    """What is known about the print itself. None: unknown."""

    file_name: str | None
    words: frozenset[str]
    filaments: frozenset[_Filament] | None
    total_s: int | None


@dataclass(frozen=True)
class _Candidate:
    plate: PlateRequirement
    colours: CandidateFact
    time: CandidateFact
    name: CandidateFact = CandidateFact.UNKNOWN
    file: CandidateFact = CandidateFact.UNKNOWN
    is_next_in_plan: bool = False

    @property
    def matches(self) -> int:
        facts = (self.name, self.colours, self.time, self.file)

        return facts.count(CandidateFact.MATCHES) + self.is_next_in_plan


def candidates_for(
    session: Session, attempt_id: UUID, model_id: UUID | None = None
) -> ModelCandidates:
    """At most three models, the one with most matches first.

    With ``model_id`` the same facts about that model, whatever they say: the owner looked it up.
    """
    attempt = attempts.get_attempt(session, attempts.present_id(session, attempt_id))
    wanted = _print_of(session, attempt)
    plates = _plates(session, model_id)
    is_search = model_id is None
    next_planned = plan().next_planned(session)
    next_plate_id = None if next_planned is None else next_planned.plate_id
    per_model: dict[UUID, list[_Candidate]] = defaultdict(list)

    for plate in plates:
        if not (is_search and _is_far_off(plate, wanted)):
            per_model[plate.model_id].append(
                _Candidate(
                    plate,
                    _same_colours(plate, wanted),
                    _same_time(plate, wanted),
                    is_next_in_plan=plate.plate_id == next_plate_id,
                )
            )

    models = _models(session, attempt, per_model)
    files = _models_with_file(session, wanted.file_name, models)
    best = [
        _best_plate(model, per_model[model.id], wanted, has_file=model.id in files)
        for model in models
    ]
    found = [one for one in best if not is_search or one.matches >= _NEEDED]
    printed_at = {model.id: _last_printed(model) for model in models}
    found.sort(key=lambda one: one.plate.name)
    found.sort(key=lambda one: (one.matches, printed_at[one.plate.model_id]), reverse=True)
    names = {model.id: model.name for model in models}
    pictures = {model.id: picture_of_model(model) for model in models}
    chosen = found[:_AT_MOST]
    printed = _printed_plates(session, attempt, [one.plate.plate_id for one in chosen])

    return ModelCandidates(
        items=[
            ModelCandidate(
                plate_id=one.plate.plate_id,
                plate_name=one.plate.name,
                model_id=one.plate.model_id,
                model_name=names[one.plate.model_id],
                picture_file_id=pictures[one.plate.model_id],
                plate_count=sum(plate.model_id == one.plate.model_id for plate in plates),
                name=one.name,
                colours=one.colours,
                time=one.time,
                file=one.file,
                is_next_in_plan=one.is_next_in_plan,
                already_printed=one.plate.plate_id in printed,
            )
            for one in chosen
        ],
        models_with_same_colours=sum(
            any(one.colours is CandidateFact.MATCHES for one in per_model[model.id])
            for model in models
        ),
    )


# --- The print ------------------------------------------------------------------------------------


def _print_of(session: Session, attempt: Attempt) -> _Print:
    job = session.get(Job, attempt.observed_job_id) if attempt.observed_job_id else None

    return _Print(
        file_name=None if attempt.label is None else _file_name(attempt.label),
        words=_words(attempt.label),
        filaments=_filaments_of(session, attempt),
        total_s=_total_s(attempt, job),
    )


def _file_name(name: str) -> str:
    """Without folder, extension and capitals."""
    lower = PurePosixPath(name.replace("\\", "/")).name.casefold()
    suffix = next((one for one in _FILE_SUFFIXES if lower.endswith(one)), "")

    return lower.removesuffix(suffix)


def _words(*names: str | None) -> frozenset[str]:
    return frozenset(word for name in names for word in _WORD.findall((name or "").casefold()))


def _filaments_of(session: Session, attempt: Attempt) -> frozenset[_Filament] | None:
    """What it printed with, only when the owner said which spool is in every slot it used. What
    the printer says about a slot is a label, which is no material."""
    used = spools.spools_of_print(session, attempt.id)
    spool_ids = {one.spool_id for one in used if one.spool_id is not None}

    if any(one.spool_id is None for one in used) or not spool_ids:
        return None

    stock = spools.list_stock(session, sorted(spool_ids))

    return _filaments((one.material, one.colour_name, one.colour_hex) for one in stock)


def _filaments(
    found: Iterable[tuple[str | None, str | None, str | None]],
) -> frozenset[_Filament] | None:
    """None when there are none, or when one of them has no material or colour."""
    filaments = set()

    for material, colour_name, colour_hex in found:
        colour = imports.colour_name(colour_name, colour_hex)

        if material is None or colour is None:
            return None

        filaments.add((material.casefold(), colour.casefold()))

    return frozenset(filaments) or None


def _total_s(attempt: Attempt, job: Job | None) -> int | None:
    """The printer's own total; else what it took, or will take from a start that was seen."""
    if job is not None and job.nominal_duration_s is not None:
        return job.nominal_duration_s

    if attempt.elapsed_s is not None and outcome_of(attempt) is AttemptState.SUCCEEDED:
        return attempt.elapsed_s

    is_start_seen = attempt.start_is in (StartKnown.SEEN, StartKnown.FIRST_REPORT)

    if not is_start_seen or job is None or job.expected_finish_at is None:
        return None

    assert attempt.started_at is not None  # noqa: S101 - its start was seen

    return int((job.expected_finish_at - attempt.started_at).total_seconds())


# --- The plates -----------------------------------------------------------------------------------


def _plates(session: Session, model_id: UUID | None) -> Sequence[PlateRequirement]:
    if model_id is not None:
        return imports.plates_for_model(session, model_id)

    found = imports.find_plates(session, PlateQuery())

    return [*found.matching, *found.missing_estimate]


def _is_far_off(plate: PlateRequirement, wanted: _Print) -> bool:
    """More than double or less than half of the print's own time: that is another print."""
    if not plate.duration_s or not wanted.total_s:
        return False

    return plate.duration_s > 2 * wanted.total_s or 2 * plate.duration_s < wanted.total_s


def _same_time(plate: PlateRequirement, wanted: _Print) -> CandidateFact:
    if not plate.duration_s or not wanted.total_s:
        return CandidateFact.UNKNOWN

    difference = abs(wanted.total_s - plate.duration_s) / plate.duration_s

    return CandidateFact.MATCHES if difference <= _TIME_WITHIN else CandidateFact.DIFFERS


def _same_colours(plate: PlateRequirement, wanted: _Print) -> CandidateFact:
    needed = _filaments(
        (one.material, one.colour_name, one.colour_hex) for one in used_channels(plate)
    )

    if needed is None or wanted.filaments is None:
        return CandidateFact.UNKNOWN

    return CandidateFact.MATCHES if needed == wanted.filaments else CandidateFact.DIFFERS


def _best_plate(
    model: ModelSummary, plates: Sequence[_Candidate], wanted: _Print, *, has_file: bool
) -> _Candidate:
    """The plate with most matches stands for its model; a tie goes to the first in the slicer."""
    best = max(plates, key=lambda one: one.matches)

    return replace(
        best,
        name=_same_name(model, wanted),
        file=_same_file(model, wanted, has_file=has_file),
    )


def _same_name(model: ModelSummary, wanted: _Print) -> CandidateFact:
    if wanted.file_name is None:
        return CandidateFact.UNKNOWN

    is_similar = bool(wanted.words & _words(model.name, *model.other_names))

    return CandidateFact.MATCHES if is_similar else CandidateFact.DIFFERS


def _same_file(model: ModelSummary, wanted: _Print, *, has_file: bool) -> CandidateFact:
    if wanted.file_name is None:
        return CandidateFact.UNKNOWN

    return CandidateFact.MATCHES if has_file else CandidateFact.DIFFERS


# --- The models -----------------------------------------------------------------------------------


def _models(
    session: Session, attempt: Attempt, per_model: Mapping[UUID, object]
) -> list[ModelSummary]:
    """Of the same kind as the print, demo or own, and not archived."""
    summaries = library.model_summaries(session, sorted(per_model))
    leaves_samples_out = not attempt.simulated and print_kind.are_samples_demo_now(session)

    return [
        model
        for model in summaries
        if model.archived_at is None
        and not (attempt.simulated and not model.is_demo)
        and not (leaves_samples_out and model.is_demo)
    ]


def _models_with_file(
    session: Session, file_name: str | None, models: Sequence[ModelSummary]
) -> set[UUID]:
    """The models that have a file of this name.

    First all files in one go: hardly ever does any have the name, and only then it is worth asking
    whose it is.
    """
    ids = [model.id for model in models]

    if file_name is None or not _has_file(session, ids, file_name):
        return set()

    return {one for one in ids if _has_file(session, [one], file_name)}


def _has_file(session: Session, model_ids: Sequence[UUID], file_name: str) -> bool:
    return any(
        _file_name(name) == file_name for _, name in library.model_files_of(session, model_ids)
    )


def _last_printed(model: ModelSummary) -> datetime:
    last = model.last_print

    return _LONG_AGO if last is None or last.finished_at is None else last.finished_at


def _printed_plates(
    session: Session, attempt: Attempt, plate_ids: Sequence[UUID]
) -> set[UUID | None]:
    """Those that another print is of, when it runs or came out good."""
    others = session.scalars(
        select(Attempt).where(
            Attempt.plate_id.in_(plate_ids),
            Attempt.id != attempt.id,
            Attempt.merged_into_id.is_(None),
            Attempt.removed_at.is_(None),
        )
    )

    return {
        one.plate_id
        for one in others
        if outcome_of(one) in (AttemptState.RUNNING, AttemptState.SUCCEEDED)
    }
