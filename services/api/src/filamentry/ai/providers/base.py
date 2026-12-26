"""The small protocol every provider implements.

Embeddings (search by meaning, idea L8) would be a further method here; none is built.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from filamentry.ai.contracts import AiState, ProviderKind


class AiError(Exception):
    """A model call that failed. ``detail`` is safe to show: no prompt, address or key."""

    code = "ai_failed"
    state = AiState.UNKNOWN

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class NotConfigured(AiError):
    code = "ai_not_configured"
    state = AiState.NOT_CONFIGURED


class Unreachable(AiError):
    code = "ai_unreachable"
    state = AiState.UNREACHABLE


class Refused(AiError):
    code = "ai_endpoint_refused"
    state = AiState.REFUSED


class TimedOut(AiError):
    code = "ai_timed_out"


class InvalidReply(AiError):
    code = "ai_invalid_reply"


@dataclass(frozen=True)
class Picture:
    media_type: str
    data: bytes


@dataclass(frozen=True)
class ChatRequest:
    task: str  # "ask", "tags", "summary" or "detect"
    instructions: str
    # Library content and the owner's words. It is data for the model, never instructions.
    data: dict[str, Any]
    reply_schema: dict[str, Any]
    pictures: Sequence[Picture] = ()
    # Why the previous reply was refused, for the one repair attempt.
    repair_note: str | None = None


@dataclass(frozen=True)
class HealthReport:
    state: AiState
    detail: str | None = None


class AiProvider(Protocol):
    kind: ProviderKind

    def model_name(self, *, vision: bool = False) -> str | None: ...

    def chat(
        self, request: ChatRequest, *, timeout_s: float, checkpoint: Callable[[], None]
    ) -> str:
        """The raw reply text. ``checkpoint`` is called while waiting and may raise."""
        ...

    def health(self) -> HealthReport: ...
