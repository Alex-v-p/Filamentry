"""Where data may be sent, and what counts as a usable reply."""

import json
import logging
import socket
from collections.abc import Callable

import httpx
import pytest
from pydantic import SecretStr

from filamentry.ai.contracts import AiState
from filamentry.ai.providers import base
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


def test_a_sleeping_server_is_unreachable_and_has_no_other_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _resolve_to(monkeypatch, "127.0.0.1")

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    assert _provider(refuse).health().state == "unreachable"

    with pytest.raises(base.Unreachable):
        _ask(_provider(refuse))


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
