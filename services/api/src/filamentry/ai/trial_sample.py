"""The sample pictures, the example, and every picture of the app itself by its content.

They come with the app (``scripts/make_sample_trial.py`` drew them once) and are never drawn here:
another version of the drawing library would give other bytes. What a model makes of drawings says
nothing about how good detection is on a real camera.
"""

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from zipfile import ZipFile

from filamentry.ai.contracts import DetectionKind, MissReason, TrialLabel

_FOLDER = Path(__file__).with_name("sample_trial")
_KNOWN = Path(__file__).with_name("known_pictures.json")

MEDIA_TYPE = "image/png"


@dataclass(frozen=True)
class SamplePicture:
    name: str
    label: TrialLabel
    explanation: str | None  # a code, for what detection easily gets wrong
    size_bytes: int
    sha256: str
    pixel_sha256: str


@dataclass(frozen=True)
class PreparedScore:
    """What the example says of one picture. One of the two is None."""

    scores: dict[str, float] | None
    reason: MissReason | None


@lru_cache(maxsize=1)
def sample_pictures() -> tuple[SamplePicture, ...]:
    """In the order of the trial."""
    rows = json.loads((_FOLDER / "pictures.json").read_text())

    return tuple(SamplePicture(**{**row, "label": TrialLabel(row["label"])}) for row in rows)


@lru_cache(maxsize=1)
def explanations() -> dict[str, str]:
    return {one.name: one.explanation for one in sample_pictures() if one.explanation}


@lru_cache(maxsize=1)
def prepared_scores() -> dict[str, PreparedScore]:
    """By the name of the picture. Made up beforehand: no model gave them."""
    rows = json.loads((_FOLDER / "example_scores.json").read_text())

    return {
        name: PreparedScore(
            scores=None if given is None else dict(zip(DetectionKind, given, strict=True)),
            reason=MissReason.MODEL_TIMEOUT if given is None else None,
        )
        for name, given in rows.items()
    }


def data_of(name: str) -> bytes:
    with ZipFile(_FOLDER / "pictures.zip") as archive:
        return archive.read(name)


# ── Pictures of the app itself ──────────────────────────────────────────────────────────────────
@lru_cache(maxsize=1)
def _known() -> tuple[frozenset[str], frozenset[str]]:
    lists = json.loads(_KNOWN.read_text())

    return frozenset(lists["files"]), frozenset(lists["pixels"])


def is_known_file(sha256: str) -> bool:
    """Of the recording or of any version of the sample set, also without demo data loaded."""
    return sha256 in _known()[0]


def is_known_picture(pixel_sha256: str) -> bool:
    return pixel_sha256 in _known()[1]
