"""The sample AI: a few answers that were prepared for the sample models. It runs inside Filamentry
and sends nothing.

It never guesses. What wasn't prepared gets ``NoSampleAnswer``, and ``sample_scope`` keeps
everything that is the owner's own away from it.
"""

import hashlib
import json
import math
import re
from collections.abc import Callable, Sequence
from typing import Any

from filamentry.ai.contracts import AiState, ProviderKind
from filamentry.ai.providers.base import AiError, ChatRequest, HealthReport

LAST_PRINT_QUESTION = "what did i print last"

# The questions of the design's boards, as ``_plain`` writes them.
QUESTIONS: dict[str, dict[str, Any]] = {
    "which version fit and what did i change": {"intent": "compare_versions", "args": {}},
    "small parts under 50 g of black petg": {
        "intent": "find_plates",
        "args": {"max_grams": "50", "material": "PETG", "colour_name": "Black"},
    },
    LAST_PRINT_QUESTION: {"intent": "print_status", "args": {}},
    "why can t i fit this job": {"intent": "explain_spool_fit", "args": {}},
    "is something wrong with this print": {"intent": "print_status", "args": {}},
}

# (name of the sample model, one of its collections) -> its tags.
TAGS = {
    ("Split Ethernet sleeve", "Apartment"): ("cable management",),
    ("NAS drive rail", "Storage"): ("bracket",),
    ("Four-bay gauge", "Storage"): ("holder",),
    ("Two-piece sample", "Parser tests"): ("pyramid",),
}

DESCRIPTIONS = {
    "Split Ethernet sleeve": "A sleeve that takes a network cable through a wall.",
    "NAS drive rail": "A rail that holds a drive in the NAS enclosure.",
    "Cable comb, 7 slots": "A comb that keeps cables side by side.",
    "Headphone hook": "A hook for headphones.",
}

# Words that mean nearly the same get one place in the space of meanings.
RELATED_WORDS = (
    ("cable", "cables", "wire", "wires", "cord", "cords"),
    ("comb", "place", "tidy", "organiser"),
    ("hook", "hooks", "hanger"),
    ("tray", "trays", "box", "container"),
    ("label", "labels", "sign"),
)
DIMENSIONS = 256


class NoSampleAnswer(AiError):
    code = "no_sample_answer"

    def __init__(self) -> None:
        super().__init__("The sample AI has no answer for this.")


def _plain(question: str) -> str:
    return " ".join(re.findall(r"\w+", question.casefold()))


def asks_for_last_print(question: str) -> bool:
    return _plain(question) == LAST_PRINT_QUESTION


def _ask(data: dict[str, Any]) -> dict[str, Any]:
    question = data["question"]
    answer = QUESTIONS.get(_plain(question))

    if answer is not None:
        return answer

    # These examples use the name or filament of an item in the library.
    revision = re.fullmatch(r"Which revision of (.+) fits\?", question, re.IGNORECASE)
    if revision:
        return {"intent": "compare_versions", "args": {"model_text": revision[1]}}

    grams = re.fullmatch(
        r"What can I print with less than 50 g(?: of (.+) (\S+))?\?", question, re.IGNORECASE
    )
    if grams:
        args = {} if grams[1] is None else {"colour_name": grams[1], "material": grams[2]}
        return {"intent": "find_plates", "args": args}

    raise NoSampleAnswer


def _tags(data: dict[str, Any]) -> dict[str, Any]:
    tags = {tag for place in data["collections"] for tag in TAGS.get((data["name"], place), ())}

    return {"tags": [{"tag": tag, "evidence": ["name"]} for tag in sorted(tags)]}


def _summary(data: dict[str, Any]) -> dict[str, Any]:
    description = DESCRIPTIONS.get(data["name"])

    if description is None:
        raise NoSampleAnswer

    return {"summary": None, "description": description}


_REPLIES: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "ask": _ask,
    "tags": _tags,
    "summary": _summary,
}


def _axis(word: str) -> int:
    key = next((group[0] for group in RELATED_WORDS if word in group), word)

    return int.from_bytes(hashlib.sha256(key.encode()).digest()[:4]) % DIMENSIONS


def _vector(text: str) -> list[float]:
    vector = [0.0] * DIMENSIONS

    for word in _plain(text).split():
        vector[_axis(word)] += 1.0

    length = math.sqrt(sum(value * value for value in vector))

    return [value / length for value in vector] if length else vector


class SampleProvider:
    kind = ProviderKind.FAKE

    def model_name(self, *, vision: bool = False) -> str:
        return "Sample AI"

    def chat(
        self, request: ChatRequest, *, timeout_s: float, checkpoint: Callable[[], None]
    ) -> str:
        checkpoint()
        reply = _REPLIES.get(request.task)

        # Also for pictures: it recognises nothing, so it never says that it looked at one.
        if reply is None:
            raise NoSampleAnswer

        return json.dumps(reply(request.data))

    def embedding_model_name(self) -> str:
        return "Sample AI"

    def embeddings(
        self, texts: Sequence[str], *, timeout_s: float, checkpoint: Callable[[], None]
    ) -> list[list[float]]:
        checkpoint()

        return [_vector(text) for text in texts]

    def health(self) -> HealthReport:
        return HealthReport(AiState.READY)
