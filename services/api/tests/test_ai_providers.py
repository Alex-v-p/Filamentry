"""Where data may be sent, and what counts as a usable reply."""

import asyncio
import json
import logging
import socket
from collections.abc import Callable

import httpx
import pytest
from pydantic import SecretStr

from filamentry.ai.contracts import AiState
from filamentry.ai.providers import base
from filamentry.ai.providers.fake import FakeProvider
from filamentry.ai.providers.openai_compatible import OpenAiCompatibleProvider
from filamentry.ai.replies import TagsReply, ask_model
from filamentry.core.settings import Settings

KEY = "synthetic-test-key"


def _resolve_to(monkeypatch: pytest.MonkeyPatch, *addresses: str) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(None, None, None, "", (item, 11434)) for item in addresses],
    )


def _provider(
    handler: Callable[[httpx.Request], httpx.Response],
    model: str = "llama3",
    sent: list[httpx.Request] | None = None,
) -> OpenAiCompatibleProvider:
    def transport(request: httpx.Request) -> httpx.Response:
        if sent is not None:
            sent.append(request)

        return handler(request)

    settings = Settings(
        ai_provider="openai_compatible",
        ai_base_url="http://ai.home.arpa:11434/v1",
        ai_api_key=SecretStr(KEY),
        ai_text_model=model,
    )

    return OpenAiCompatibleProvider(settings, httpx.MockTransport(transport))


def _reply(text: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


def _ask(provider: OpenAiCompatibleProvider) -> TagsReply:
    request = base.ChatRequest("tags", "Suggest.", {"name": "x"}, TagsReply.model_json_schema())

    return ask_model(provider, request, TagsReply, timeout_s=5)


@pytest.mark.parametrize(
    "addresses",
    [("8.8.8.8",), ("192.168.1.5", "1.1.1.1"), ("::ffff:8.8.8.8",), ("0.0.0.0",)],  # noqa: S104 - a test value, nothing binds
)
def test_a_public_address_is_refused_before_anything_is_sent(
    monkeypatch: pytest.MonkeyPatch, addresses: tuple[str, ...]
) -> None:
    _resolve_to(monkeypatch, *addresses)
    sent: list[httpx.Request] = []

    with pytest.raises(base.Refused):
        _ask(_provider(lambda request: _reply("{}"), sent=sent))

    assert not sent


def test_the_checked_address_is_connected_to_and_a_redirect_is_not_followed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _resolve_to(monkeypatch, "192.168.1.5")
    sent: list[httpx.Request] = []
    redirect = httpx.Response(302, headers={"location": "https://elsewhere.example/v1"})

    with pytest.raises(base.Refused):
        _ask(_provider(lambda request: redirect, sent=sent))

    assert len(sent) == 1
    assert sent[0].url.host == "192.168.1.5"
    assert sent[0].headers["host"] == "ai.home.arpa:11434"


def test_a_cloud_model_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _resolve_to(monkeypatch, "127.0.0.1")
    sent: list[httpx.Request] = []

    with pytest.raises(base.Refused):
        _ask(_provider(lambda request: _reply("{}"), model="gpt-oss:120b-Cloud", sent=sent))

    assert not sent


def test_one_bad_reply_is_repaired_and_a_second_one_fails(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _resolve_to(monkeypatch, "127.0.0.1")
    replies = iter(["not json", '```json\n{"tags": []}\n```'])
    sent: list[httpx.Request] = []

    with caplog.at_level(logging.DEBUG):
        assert _ask(_provider(lambda request: _reply(next(replies)), sent=sent)).tags == []

        with pytest.raises(base.InvalidReply):
            _ask(_provider(lambda request: _reply("still not json"), sent=sent))

    assert len(sent) == 4
    assert "previous reply" in json.loads(sent[1].content)["messages"][0]["content"]
    assert KEY not in caplog.text


def test_a_response_still_waiting_for_headers_is_cancelled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _resolve_to(monkeypatch, "127.0.0.1")
    cancelled = False

    async def slow_headers(_: httpx.Request) -> httpx.Response:
        nonlocal cancelled

        try:
            await asyncio.sleep(10)
        finally:
            cancelled = True

        return _reply("{}")

    provider = OpenAiCompatibleProvider(
        Settings(ai_base_url="http://ai.home.arpa/v1", ai_text_model="llama3"),
        httpx.MockTransport(slow_headers),
    )

    with pytest.raises(base.TimedOut):
        provider.chat(
            base.ChatRequest("tags", "Suggest.", {}, {}), timeout_s=0.05, checkpoint=lambda: None
        )

    assert cancelled


def test_a_sleeping_server_is_unreachable_and_has_no_other_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _resolve_to(monkeypatch, "127.0.0.1")

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    assert _provider(refuse).health().state == "unreachable"

    with pytest.raises(base.Unreachable):
        _ask(_provider(refuse))


@pytest.mark.parametrize("status_code", [400, 500])
def test_an_answer_with_an_error_is_not_a_server_that_is_gone(
    monkeypatch: pytest.MonkeyPatch, status_code: int
) -> None:
    _resolve_to(monkeypatch, "127.0.0.1")
    provider = _provider(lambda request: httpx.Response(status_code))

    with pytest.raises(base.RequestFailed):
        _ask(provider)

    # An address that can't even list its models is of no use, whatever it answers.
    report = provider.health()
    assert (report.state, report.code) == (AiState.UNREACHABLE, "ai_unreachable")


def test_a_model_listed_with_the_latest_tag_is_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    _resolve_to(monkeypatch, "192.168.1.5")
    provider = _provider(
        lambda request: httpx.Response(200, json={"data": [{"id": "llama3:latest"}]})
    )

    assert provider.health().state is AiState.READY


def test_an_unusable_address_is_refused_rather_than_crashing() -> None:
    settings = Settings(
        ai_provider="openai_compatible",
        ai_base_url="http://localhost:not-a-port/v1",
        ai_text_model="llama3",
    )

    assert OpenAiCompatibleProvider(settings).health().state is AiState.REFUSED


def _with_every_model(
    handler: Callable[[httpx.Request], httpx.Response], embedding_model: str = "embed"
) -> OpenAiCompatibleProvider:
    settings = Settings(
        ai_provider="openai_compatible",
        ai_base_url="http://ai.home.arpa:11434/v1",
        ai_text_model="llama3",
        ai_vision_model="look",
        ai_embedding_model=embedding_model,
    )

    return OpenAiCompatibleProvider(settings, httpx.MockTransport(handler))


def _compare(provider: OpenAiCompatibleProvider) -> list[list[float]]:
    return provider.embeddings(["cable", "wire"], timeout_s=5, checkpoint=lambda: None)


def _look(provider: OpenAiCompatibleProvider) -> str:
    picture = base.Picture("image/png", b"synthetic")

    return provider.chat(
        base.ChatRequest("detect", "", {}, {}, pictures=[picture]),
        timeout_s=5,
        checkpoint=lambda: None,
    )


@pytest.mark.parametrize("ask", [_compare, _look])
def test_pictures_and_embeddings_only_go_to_the_own_network_and_follow_no_redirect(
    monkeypatch: pytest.MonkeyPatch, ask: Callable[[OpenAiCompatibleProvider], object]
) -> None:
    sent: list[httpx.Request] = []

    def redirect(request: httpx.Request) -> httpx.Response:
        sent.append(request)

        return httpx.Response(307, headers={"location": "https://elsewhere.example/v1"})

    _resolve_to(monkeypatch, "8.8.8.8")

    with pytest.raises(base.Refused):
        ask(_with_every_model(redirect))

    assert not sent
    _resolve_to(monkeypatch, "10.0.0.5")

    with pytest.raises(base.Refused):
        ask(_with_every_model(redirect))

    assert [request.url.host for request in sent] == ["10.0.0.5"]


def test_vectors_come_in_the_order_of_the_texts(monkeypatch: pytest.MonkeyPatch) -> None:
    _resolve_to(monkeypatch, "127.0.0.1")
    entries = [{"index": 1, "embedding": [0, 1]}, {"index": 0, "embedding": [1, 0]}]
    provider = _with_every_model(lambda _: httpx.Response(200, json={"data": entries}))

    assert _compare(provider) == [[1, 0], [0, 1]]


@pytest.mark.parametrize(
    "entries",
    [
        [{"index": 0, "embedding": [1, 0]}],
        [{"index": 0, "embedding": [1, 0]}, {"index": 1, "embedding": [1]}],
        [{"index": 0, "embedding": []}, {"index": 1, "embedding": []}],
        [{"index": 0}, {"index": 1}],
    ],
)
def test_vectors_that_cannot_be_compared_are_no_answer(
    monkeypatch: pytest.MonkeyPatch, entries: list[dict[str, object]]
) -> None:
    _resolve_to(monkeypatch, "127.0.0.1")

    with pytest.raises(base.InvalidReply):
        _compare(_with_every_model(lambda _: httpx.Response(200, json={"data": entries})))


def test_a_cloud_model_for_embeddings_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _resolve_to(monkeypatch, "127.0.0.1")
    sent: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)

        return _reply("{}")

    with pytest.raises(base.Refused):
        _compare(_with_every_model(answer, embedding_model="embed:cloud"))

    assert not sent


def test_a_repair_only_gets_the_time_that_is_left(monkeypatch: pytest.MonkeyPatch) -> None:
    now = iter([0.0, 1.0, 61.0])
    monkeypatch.setattr("filamentry.ai.replies.time.monotonic", lambda: next(now))
    asked: list[float] = []

    class Slow(FakeProvider):
        def chat(self, request: base.ChatRequest, *, timeout_s: float, **_: object) -> str:
            asked.append(timeout_s)

            return "not json"

    with pytest.raises(base.TimedOut):
        ask_model(Slow(), base.ChatRequest("tags", "", {}, {}), TagsReply, timeout_s=60)

    assert asked == [59.0]
