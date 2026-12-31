"""``python -m filamentry.ai.meaning_check``: is the limit of search by meaning right for the
owner's embedding model?

It sends a few made-up texts to his node, prints how close each pair is, and changes nothing. It
says nothing about how good search by meaning is in general.
"""

import sys

import numpy as np

from filamentry.ai import meaning, service
from filamentry.ai.providers.base import AiError, AiProvider
from filamentry.core.database import get_session_factory
from filamentry.core.errors import DomainError

# D8, criterion 10: the question, and the texts of the model it has to find.
QUESTION = "something to hold wires in place"
WANTED_TEXTS = ("Cable comb, 7 slots", "cable")
# "hold" and "hook" only look alike.
LOOK_ALIKES = (("hold", "Headphone hook"), ("hold", "hook"))


def _closeness(provider: AiProvider, pairs: list[tuple[str, str]]) -> list[float]:
    texts = list(dict.fromkeys(text for pair in pairs for text in pair))
    vectors = provider.embeddings(texts, timeout_s=60, checkpoint=lambda: None)
    by_text = {
        text: np.asarray(vector) / (np.linalg.norm(vector) or 1)
        for text, vector in zip(texts, vectors, strict=True)
    }

    return [float(by_text[first] @ by_text[second]) for first, second in pairs]


def report(provider: AiProvider) -> list[str]:
    """What is printed. The best pair for the wanted model has to reach the limit, and no pair of
    look-alikes may."""
    wanted = [(group, text) for group in meaning.word_groups(QUESTION) for text in WANTED_TEXTS]
    scores = _closeness(provider, [*wanted, *LOOK_ALIKES])
    best_score, best_pair = max(zip(scores[: len(wanted)], wanted, strict=True))
    look_alike = max(scores[len(wanted) :])
    limit = meaning.NODE_LIMITS.lowest_score
    lines = [
        f"Embedding model: {provider.embedding_model_name()}",
        f"Limit now: {limit:.2f}",
        f"Closest for Cable comb: “{best_pair[0]}” and “{best_pair[1]}”, {best_score:.2f}",
        f"Closest of hold and hook: {look_alike:.2f}",
        f"D8 criterion 10: {'right' if best_score >= limit else 'WRONG, not found'}",
        f"hold and hook: {'right' if look_alike < limit else 'WRONG, counted as a reason'}",
    ]

    if look_alike < best_score:
        lines.append(
            f"A limit that would do it: {(look_alike + best_score) / 2:.2f}"
            f" (between {look_alike:.2f} and {best_score:.2f})"
        )
    else:
        lines.append("No limit does both with this embedding model.")

    return lines


def _say(line: str) -> None:
    sys.stdout.write(f"{line}\n")


def main() -> int:
    # Never committed: reading the switches must not create them.
    with get_session_factory()() as session:
        try:
            provider = service.node_to_test(session)
        except DomainError as error:
            _say(error.detail)

            return 1

    if provider.embedding_model_name() is None:
        _say("Search by meaning is not set up.")

        return 1

    try:
        _say("\n".join(report(provider)))
    except AiError as error:
        _say(error.detail)

        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
