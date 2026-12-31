"""How a print turned out, in words: the line under "Saved the result of" and "Corrected".

The words are those of docs/design/D9.md, "What is written down": Good, Partly good, Failed,
Cancelled and Result unknown for a print; Fits, Poor fit, Print failed and Not checked for a fit.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from uuid import UUID

from filamentry.activity.contracts import LinkedItem, Wording
from filamentry.library.contracts import FitResult
from filamentry.printer.contracts import AttemptState
from filamentry.printer.history_format import duration_change, quoted

_OUTCOME_WORDS = {
    AttemptState.RUNNING: "Printing",
    AttemptState.SUCCEEDED: "Good",
    AttemptState.FAILED: "Failed",
    AttemptState.CANCELLED: "Cancelled",
    AttemptState.ENDED_UNKNOWN: "Result unknown",
}

_FIT_WORDS = {
    FitResult.UNTESTED: "Not checked",
    FitResult.FIT_CONFIRMED: "Fits",
    FitResult.POOR_FIT: "Poor fit",
    FitResult.FAILED: "Print failed",
}


@dataclass(frozen=True)
class PartAnswer:
    """What the owner said about one part revision on the plate. None: nothing yet."""

    part: LinkedItem | None
    copies: int
    good: int | None
    failed: int | None
    fit: FitResult


@dataclass(frozen=True)
class Answers:
    """Everything the owner can say about a print, except what it used."""

    state: AttemptState
    label: str | None = None
    notes: str | None = None
    elapsed_s: int | None = None
    parts: Mapping[UUID, PartAnswer] = field(default_factory=dict)
    # False: other parts may have been on the plate too.
    contents_known: bool = False

    @property
    def outcome(self) -> str:
        """Cancelled stays Cancelled, also with a good piece."""
        good = sum(part.good or 0 for part in self.parts.values())
        failed = sum(part.failed or 0 for part in self.parts.values())

        if self.state in (AttemptState.SUCCEEDED, AttemptState.FAILED) and good and failed:
            return "Partly good"

        return _OUTCOME_WORDS[self.state]

    def is_same_result(self, other: Answers) -> bool:
        """Leaves out parts nobody said anything about, and the note and the duration."""
        return (self.state, self._counted) == (other.state, other._counted)

    @property
    def _counted(self) -> dict[UUID, tuple[int | None, int | None, FitResult]]:
        nothing = (None, None, FitResult.UNTESTED)
        said = {
            revision_id: (part.good, part.failed, part.fit)
            for revision_id, part in self.parts.items()
        }

        return {revision_id: answer for revision_id, answer in said.items() if answer != nothing}


@dataclass(frozen=True)
class MarkedPieces:
    """Pieces that were counted as good and turned out to be failed, or the other way round."""

    number: int
    part: LinkedItem
    as_good: bool
    good_before: int
    good_after: int


def outcome_line(answers: Answers) -> list[Wording]:
    """ "Printed, fits.", or "Good." when nobody said anything about the fit."""
    given = [part for part in answers.parts.values() if part.fit is not FitResult.UNTESTED]
    outcome = answers.outcome

    if len(answers.parts) > 1:
        return [f"{outcome}.", *(t"{_called(part)}: {fit_word(part.fit)}." for part in given)]

    # A failed print that is also said to have failed has nothing to add.
    if not given or given[0].fit is FitResult.FAILED:
        return [f"{outcome}."]

    printed = "Printed" if outcome == "Good" else outcome

    return [f"{printed}, {fit_word(given[0].fit).lower()}."]


def changed_lines(before: Answers, after: Answers) -> list[Wording]:
    """Old to new, one line per value that changed."""
    lines: list[Wording] = []

    if before.outcome != after.outcome:
        lines.append(f"{before.outcome} to {after.outcome}.")

    for revision_id, new in after.parts.items():
        lines += _part_lines(before.parts[revision_id], new, is_only=len(after.parts) == 1)

    if before.elapsed_s != after.elapsed_s:
        lines.append(f"Print time {duration_change(before.elapsed_s, after.elapsed_s)}.")

    if before.label != after.label:
        lines.append(f"Name {quoted(before.label)} to {quoted(after.label)}.")
    if before.notes != after.notes:
        lines.append(f"Note {quoted(before.notes)} to {quoted(after.notes)}.")

    return lines


def marked_pieces(before: Answers, after: Answers) -> MarkedPieces | None:
    """None when anything else changed too: an entry is undone as a whole."""
    if (before.state, before.notes, before.elapsed_s) != (
        after.state,
        after.notes,
        after.elapsed_s,
    ):
        return None

    changed = [
        (before.parts[revision_id], new)
        for revision_id, new in after.parts.items()
        if before.parts[revision_id] != new
    ]

    if len(changed) != 1:
        return None

    [(old, new)] = changed

    if old.fit is not new.fit or new.part is None or None in (old.good, old.failed):
        return None

    good_before, good_after = old.good or 0, new.good or 0
    moved = good_after - good_before

    # Pieces that nobody checked before were not moved from one count to the other.
    if new.good is None or new.failed is None or moved != (old.failed or 0) - new.failed:
        return None

    return MarkedPieces(abs(moved), new.part, moved > 0, good_before, good_after)


def _part_lines(old: PartAnswer, new: PartAnswer, *, is_only: bool) -> list[Wording]:
    texts = []

    if old.good != new.good:
        texts.append(f"good pieces {_count(old.good)} to {_count(new.good)}.")
    elif old.failed != new.failed:
        texts.append(f"failed pieces {_count(old.failed)} to {_count(new.failed)}.")

    if old.fit is not new.fit:
        texts.append(f"{fit_word(old.fit)} to {fit_word(new.fit)}.")

    if is_only:
        return [text[:1].upper() + text[1:] for text in texts]

    return [t"{_called(new)}: {text}" for text in texts]


def _called(part: PartAnswer) -> LinkedItem | str:
    return part.part or "A part"


def fit_word(verdict: FitResult) -> str:
    return _FIT_WORDS[verdict]


def _count(pieces: int | None) -> str:
    return "unknown" if pieces is None else f"{pieces}"
