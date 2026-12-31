"""Ollama, llama.cpp, vLLM and LM Studio through their OpenAI-compatible API.

The address comes from the deployment settings only. No redirects, no proxy from the environment,
and nothing about the request is logged.
"""

import asyncio
import base64
import json
import math
from collections.abc import Callable, Sequence
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from filamentry.ai.contracts import AiState, ProviderKind
from filamentry.ai.providers.address import private_address
from filamentry.ai.providers.base import (
    AiError,
    ChatRequest,
    HealthReport,
    InvalidReply,
    ModelMissing,
    NotConfigured,
    Refused,
    RequestFailed,
    TimedOut,
    Unreachable,
)
from filamentry.core.settings import Settings

CONNECT_TIMEOUT_S = 3.0
# Name lookup, connect and read together stay within the 5 s before plain search takes over.
HEALTH_TIMEOUT_S = 2.0
MAX_REPLY_BYTES = 1_000_000
# A vector is long: about 20 kB of JSON per text.
MAX_VECTORS_BYTES = 16_000_000


class OpenAiCompatibleProvider:
    kind = ProviderKind.OPENAI_COMPATIBLE

    def __init__(
        self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.settings = settings
        self.transport = transport

    def model_name(self, *, vision: bool = False) -> str | None:
        return self.settings.ai_vision_model if vision else self.settings.ai_text_model

    def _checked_model(self, *, vision: bool) -> str:
        kind = "vision" if vision else "text"

        return self._allowed_model(self.model_name(vision=vision), kind)

    @staticmethod
    def _allowed_model(model: str | None, kind: str) -> str:
        if not model:
            raise NotConfigured(f"No {kind} model is configured.")

        # Ollama serves hosted models under names such as "gpt-oss:120b-cloud".
        if model.strip().casefold().endswith("cloud"):
            raise Refused("Cloud models are not allowed: data must stay on your own machine.")

        return model

    def _target(self, path: str) -> tuple[str, dict[str, str], dict[str, Any]]:
        """The URL with the checked IP address, plus the headers and TLS name for the host."""
        base = self.settings.ai_base_url

        if not base:
            raise NotConfigured("No AI address is configured.")

        unusable = Refused("The AI address must be a plain http or https URL.")

        try:
            parts = urlsplit(base)
            port = parts.port or (443 if parts.scheme == "https" else 80)
        except ValueError as error:
            raise unusable from error

        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username:
            raise unusable

        address = private_address(parts.hostname, port)
        netloc = f"[{address}]:{port}" if ":" in address else f"{address}:{port}"
        url = urlunsplit((parts.scheme, netloc, parts.path.rstrip("/") + path, "", ""))
        headers = {"Host": parts.netloc}

        if self.settings.ai_api_key:
            headers["Authorization"] = f"Bearer {self.settings.ai_api_key.get_secret_value()}"

        return url, headers, {"sni_hostname": parts.hostname}

    def _request(
        self,
        method: str,
        path: str,
        *,
        timeout_s: float,
        checkpoint: Callable[[], None] = lambda: None,
        body: dict[str, Any] | None = None,
        max_bytes: int = MAX_REPLY_BYTES,
    ) -> Any:
        # Also renews the job's lease and notices a cancel before the model starts working.
        checkpoint()
        url, headers, extensions = self._target(path)
        return asyncio.run(
            self._read(method, url, headers, extensions, body, timeout_s, checkpoint, max_bytes)
        )

    async def _read(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        extensions: dict[str, Any],
        body: dict[str, Any] | None,
        timeout_s: float,
        checkpoint: Callable[[], None],
        max_bytes: int,
    ) -> Any:
        timeout = httpx.Timeout(timeout_s, connect=min(CONNECT_TIMEOUT_S, timeout_s))
        received = bytearray()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_s

        try:
            # The HTTP read timeout is per read. This deadline also covers trickled headers.
            async with (
                asyncio.timeout_at(deadline),
                httpx.AsyncClient(
                    transport=self.transport,
                    trust_env=False,
                    follow_redirects=False,
                    timeout=timeout,
                ) as client,
                client.stream(
                    method, url, headers=headers, json=body, extensions=extensions
                ) as response,
            ):
                if loop.time() >= deadline:
                    raise TimedOut("The AI took too long to answer.")

                if response.is_redirect:
                    raise Refused("The AI address redirects elsewhere, which is not followed.")

                if response.is_error:
                    raise RequestFailed(
                        f"The AI server answered with error {response.status_code}."
                    )

                async for chunk in response.aiter_bytes():
                    received.extend(chunk)
                    checkpoint()

                    if loop.time() >= deadline:
                        raise TimedOut("The AI took too long to answer.")

                    if len(received) > max_bytes:
                        raise InvalidReply("The AI reply was too large.")
        except httpx.ConnectError as error:
            raise Unreachable("The AI server is not reachable. It may be asleep.") from error
        except httpx.ConnectTimeout as error:
            raise Unreachable("The AI server is not reachable. It may be asleep.") from error
        except (httpx.TimeoutException, TimeoutError) as error:
            raise TimedOut("The AI took too long to answer.") from error
        except httpx.HTTPError as error:
            raise Unreachable("The connection to the AI server broke off.") from error

        try:
            return json.loads(received)
        except (ValueError, RecursionError) as error:
            raise InvalidReply("The AI server did not answer with JSON.") from error

    def chat(
        self, request: ChatRequest, *, timeout_s: float, checkpoint: Callable[[], None]
    ) -> str:
        model = self._checked_model(vision=bool(request.pictures))
        content: list[dict[str, Any]] = [
            {"type": "text", "text": json.dumps({"data": request.data}, default=str)}
        ]

        for picture in request.pictures:
            encoded = base64.b64encode(picture.data).decode("ascii")
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{picture.media_type};base64,{encoded}"},
                }
            )

        instructions = f"{request.instructions}\nReply with one JSON object matching this schema: "
        instructions += json.dumps(request.reply_schema)

        if request.repair_note:
            instructions += f"\nYour previous reply was not accepted: {request.repair_note}"

        reply = self._request(
            "POST",
            "/chat/completions",
            timeout_s=timeout_s,
            checkpoint=checkpoint,
            body={
                "model": model,
                "temperature": 0,
                "stream": False,
                "messages": [
                    {"role": "system", "content": instructions},
                    {"role": "user", "content": content},
                ],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": request.task, "schema": request.reply_schema},
                },
            },
        )

        try:
            text = reply["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            raise InvalidReply("The AI server's answer had no message.") from error

        return str(text)

    def embedding_model_name(self) -> str | None:
        return self.settings.ai_embedding_model

    def embeddings(
        self, texts: Sequence[str], *, timeout_s: float, checkpoint: Callable[[], None]
    ) -> list[list[float]]:
        """Checked like every other call: the same address, no cloud model and no redirect."""
        model = self._allowed_model(self.embedding_model_name(), "embedding")
        reply = self._request(
            "POST",
            "/embeddings",
            timeout_s=timeout_s,
            checkpoint=checkpoint,
            body={"model": model, "input": list(texts), "encoding_format": "float"},
            max_bytes=MAX_VECTORS_BYTES,
        )

        return _vectors(reply, len(texts))

    def health(self) -> HealthReport:
        """Only asks the address which models it has; no model starts working for it."""
        # The address can be of use for pictures or search by meaning alone.
        model = self.model_name()

        try:
            if model:
                self._allowed_model(model, "text")

            listing = self._request("GET", "/models", timeout_s=HEALTH_TIMEOUT_S)
            names = {str(entry["id"]) for entry in listing["data"]}
        except RequestFailed as error:
            # An address that can't even list its models is of no use, whatever it answers.
            return HealthReport(Unreachable.state, error.detail, Unreachable.code)
        except AiError as error:
            return HealthReport(error.state, error.detail, error.code)
        except KeyError, TypeError:
            return HealthReport(
                AiState.UNKNOWN,
                "The server's model list could not be read.",
                InvalidReply.code,
            )

        # Ollama lists "llama3" as "llama3:latest".
        if model and model not in names and f"{model}:latest" not in names:
            return HealthReport(
                ModelMissing.state, f"The server does not have “{model}”.", ModelMissing.code
            )

        return HealthReport(AiState.READY)


def _vectors(reply: Any, expected: int) -> list[list[float]]:
    """In the order of the texts, whatever the order of the reply."""
    try:
        entries = sorted(reply["data"], key=lambda entry: int(entry["index"]))
        positions = [int(entry["index"]) for entry in entries]
        vectors = [[float(value) for value in entry["embedding"]] for entry in entries]
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise InvalidReply("The AI server's answer had no vectors.") from error

    is_complete = positions == list(range(expected))
    lengths = {len(vector) for vector in vectors}
    is_finite = all(math.isfinite(value) for vector in vectors for value in vector)

    if not is_complete or len(lengths) > 1 or 0 in lengths or not is_finite:
        raise InvalidReply("The AI server's vectors were not usable.")

    return vectors
