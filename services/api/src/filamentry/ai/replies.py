"""One schema-checked JSON reply, with one repair attempt (H42b)."""

import re
import time
from collections.abc import Callable
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from filamentry.ai.contracts import DetectionKind
from filamentry.ai.providers.base import AiProvider, ChatRequest, InvalidReply, TimedOut
from filamentry.ai.text import PlainText, VisibleText


class Reply(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SuggestedTag(Reply):
    tag: Annotated[VisibleText, Field(min_length=1, max_length=40)]
    evidence: list[str] = []  # field names the model used


class TagsReply(Reply):
    tags: Annotated[list[SuggestedTag], Field(max_length=8)]


class SummaryReply(Reply):
    summary: Annotated[PlainText, Field(max_length=1200)] | None = None
    description: Annotated[PlainText, Field(max_length=2000)] | None = None


class Finding(Reply):
    kind: DetectionKind
    confidence: Annotated[float, Field(ge=0, le=1)]


class DetectReply(Reply):
    findings: Annotated[list[Finding], Field(max_length=10)]


class ConnectionTestReply(Reply):
    ok: bool


def _unfenced(text: str) -> str:
    """Some local models wrap their JSON in a Markdown code fence."""
    return re.sub(r"^\s*```(?:json)?|```\s*$", "", text).strip()


def ask_model[T: BaseModel](
    provider: AiProvider,
    request: ChatRequest,
    reply_type: type[T],
    *,
    timeout_s: float,
    checkpoint: Callable[[], None] = lambda: None,
) -> T:
    """Raises ``InvalidReply`` when the second reply still does not match.

    ``timeout_s`` is for both replies together: whoever waits for this turn counts on it.
    """
    repair_note = None
    ends_at = time.monotonic() + timeout_s

    for _ in range(2):
        time_left_s = ends_at - time.monotonic()

        if time_left_s <= 0:
            raise TimedOut("The AI took too long to answer.")

        attempt = ChatRequest(
            task=request.task,
            instructions=request.instructions,
            data=request.data,
            reply_schema=request.reply_schema,
            pictures=request.pictures,
            repair_note=repair_note,
        )
        text = provider.chat(attempt, timeout_s=time_left_s, checkpoint=checkpoint)

        try:
            return reply_type.model_validate_json(_unfenced(text))
        except ValidationError as error:
            repair_note = "; ".join(item["msg"] for item in error.errors()[:5])

    raise InvalidReply("The AI did not give a usable answer, also not after one retry.")
