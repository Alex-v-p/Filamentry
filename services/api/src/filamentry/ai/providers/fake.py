"""Canned, deterministic answers for demos and tests. Everything it returns is sample output.

It reads the same data a real model would get and follows simple rules, so the demo catalogue
gives sensible answers without any model.
"""

import json
import re
from collections.abc import Callable, Sequence
from typing import Any

from filamentry.ai.contracts import AiState, DetectionKind, ProviderKind
from filamentry.ai.providers.base import ChatRequest, HealthReport, NotConfigured

# Words in a model's name or aliases that lead to a sample tag (the handover's AI proposals).
SAMPLE_TAGS = (
    ("ethernet", "cable management"),
    ("cable", "cable management"),
    ("drive rail", "bracket"),
    ("two-piece sample parser", "pyramid"),
)

# Markers in the synthetic camera pictures of the replay (and of tests).
FRAME_MARKERS = (
    (b'stroke="#ffd398"', DetectionKind.LOOSE_STRANDS, 0.87),
    (b'data-scene="loose_strands"', DetectionKind.LOOSE_STRANDS, 0.87),
    (b'data-scene="part_moved"', DetectionKind.PART_MOVED, 0.87),
    (b'data-scene="lifted_corner"', DetectionKind.LIFTED_CORNER, 0.87),
    (b'opacity=".42"', DetectionKind.LIFTED_CORNER, 0.53),  # glare that looks like a lift
)

STOPWORDS = frozenset(
    {
        *("a", "an", "and", "are", "be", "can", "did", "do", "find", "for", "from", "have"),
        *("i", "in", "is", "it", "me", "my", "of", "on", "or", "show", "that", "the", "thing"),
        *("through", "to", "used", "was", "what", "which", "with"),
    }
)

COLOURS = ("black", "white", "grey", "red", "blue", "green", "orange", "yellow")
MATERIALS = ("PETG", "PLA", "ABS", "ASA", "TPU")


def _found(words: tuple[str, ...], question: str) -> str | None:
    return next((word for word in words if re.search(rf"\b{word.lower()}\b", question)), None)


def _ask_reply(question: str) -> dict[str, Any]:
    lowered = question.casefold()

    if "wrong" in lowered or "failing" in lowered:
        return {"intent": "print_status", "args": {}}

    if "why" in lowered and re.search(r"\b(fit|spool|spools|roll|rolls)\b", lowered):
        return {"intent": "explain_spool_fit", "args": {}}

    if "which version" in lowered or "what did i change" in lowered:
        return {"intent": "compare_versions", "args": {}}

    if "tag" in lowered:
        return {"intent": "suggest_tags", "args": {}}

    limit = re.search(r"(?:less than|under|below|max)\s+(\d+(?:\.\d+)?)\s*g\b", lowered)

    if limit:
        return {
            "intent": "find_plates",
            "args": {
                "max_grams": limit[1],
                "material": _found(MATERIALS, lowered),
                "colour_name": _found(COLOURS, lowered),
            },
        }

    words = [word for word in re.findall(r"[\w-]+", lowered) if word not in STOPWORDS]

    return {"intent": "search_library", "args": {"text": " ".join(words) or None}}


def _tag_reply(data: dict[str, Any]) -> dict[str, Any]:
    names = " ".join([data["name"], *data["aliases"], *data["collections"]]).casefold()
    tags = [
        {"tag": tag, "evidence": ["name"]}
        for marker, tag in SAMPLE_TAGS
        if all(part in names for part in marker.split(" "))
    ]

    return {"tags": list({entry["tag"]: entry for entry in tags}.values())}


def _summary_reply(data: dict[str, Any]) -> dict[str, Any]:
    fits = [
        f"revision {revision['label']}: {revision['fit'].replace('_', ' ')}"
        for part in data["parts"]
        for revision in part["revisions"]
    ]
    history = "; ".join(fits) or "no revisions yet"

    return {
        "summary": f"Sample summary of {data['name']}: {history}.",
        "description": data["description"] or f"Sample description of {data['name']}.",
    }


class FakeProvider:
    kind = ProviderKind.FAKE

    def model_name(self, *, vision: bool = False) -> str:
        return "sample-vision-1" if vision else "sample-text-1"

    def chat(
        self, request: ChatRequest, *, timeout_s: float, checkpoint: Callable[[], None]
    ) -> str:
        checkpoint()

        if request.task == "detect":
            picture = request.pictures[0].data
            findings = [
                {"kind": kind, "confidence": confidence}
                for marker, kind, confidence in FRAME_MARKERS
                if marker in picture
            ]
            return json.dumps({"findings": findings})

        replies: dict[str, Callable[[], dict[str, Any]]] = {
            "ask": lambda: _ask_reply(request.data["question"]),
            "tags": lambda: _tag_reply(request.data),
            "summary": lambda: _summary_reply(request.data),
            "connection_test": lambda: {"ok": True},
        }

        return json.dumps(replies[request.task]())

    def embedding_model_name(self) -> None:
        return None

    def embeddings(
        self, texts: Sequence[str], *, timeout_s: float, checkpoint: Callable[[], None]
    ) -> list[list[float]]:
        raise NotConfigured("Search by meaning is not set up.")

    def health(self) -> HealthReport:
        return HealthReport(AiState.READY, "Sample AI: answers are canned.")
