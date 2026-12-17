"""Offline unit tests for the OpenAI-compatible LLM HTTP client."""

from __future__ import annotations

import json

import httpx
import pytest

from jobhunt.llm import ChatMessage, LlmError, chat_completion, resolve_api_key
from jobhunt.models import LlmConfig


def test_resolve_api_key_optional_and_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    no_key_cfg = LlmConfig(base_url="http://127.0.0.1:11434/v1", model="qwen2.5:14b")
    assert resolve_api_key(no_key_cfg) is None

    keyed_cfg = LlmConfig(
        base_url="http://127.0.0.1:11434/v1",
        model="qwen2.5:14b",
        api_key_env="JOBHUNT_TEST_API_KEY",
    )
    monkeypatch.delenv("JOBHUNT_TEST_API_KEY", raising=False)
    with pytest.raises(ValueError, match="JOBHUNT_TEST_API_KEY"):
        resolve_api_key(keyed_cfg)

    monkeypatch.setenv("JOBHUNT_TEST_API_KEY", "   ")
    with pytest.raises(ValueError, match="JOBHUNT_TEST_API_KEY"):
        resolve_api_key(keyed_cfg)

    monkeypatch.setenv("JOBHUNT_TEST_API_KEY", "  holocron-secret-token  ")
    assert resolve_api_key(keyed_cfg) == "holocron-secret-token"


def test_chat_completion_sends_openai_payload_and_bearer_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("JOBHUNT_TEST_API_KEY", "rebel-token-42")
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-1",
                "choices": [{"message": {"role": "assistant", "content": "  {\"ok\": true}  "}}],
            },
        )

    cfg = LlmConfig(
        base_url="http://127.0.0.1:11434/v1/",
        model="qwen2.5:14b",
        api_key_env="JOBHUNT_TEST_API_KEY",
    )
    messages = [
        ChatMessage(role="system", content="You evaluate starship roles."),
        ChatMessage(role="user", content="Evaluate T-65 operations role."),
    ]

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        reply = chat_completion(cfg, messages, temperature=0.1, client=client)

    assert reply == '{"ok": true}'
    assert captured["method"] == "POST"
    assert captured["url"] == "http://127.0.0.1:11434/v1/chat/completions"
    assert captured["auth"] == "Bearer rebel-token-42"
    assert captured["body"] == {
        "model": "qwen2.5:14b",
        "messages": [
            {"role": "system", "content": "You evaluate starship roles."},
            {"role": "user", "content": "Evaluate T-65 operations role."},
        ],
        "temperature": 0.1,
    }


def test_chat_completion_omits_auth_header_when_no_api_key_env() -> None:
    seen_auth: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers.get("authorization"))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": "ok"}}]},
        )

    cfg = LlmConfig(base_url="http://192.168.1.50:11434/v1", model="qwen2.5:14b")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        reply = chat_completion(cfg, [ChatMessage(role="user", content="ping")], client=client)

    assert reply == "ok"
    assert seen_auth == [None]


def test_chat_completion_rejects_public_host_before_http_request() -> None:
    called = False

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={"choices": [{"message": {"content": "should not run"}}]})

    cfg = LlmConfig(
        base_url="https://api.example.com/v1",
        model="gpt-4o-mini",
        allow_remote=False,
    )
    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as client,
        pytest.raises(ValueError, match="non-private IP"),
    ):
        chat_completion(
            cfg,
            [ChatMessage(role="user", content="ping")],
            client=client,
            resolver=lambda _host: ["93.184.216.34"],
        )

    assert called is False


def test_chat_completion_allows_remote_when_opted_in() -> None:
    cfg = LlmConfig(
        base_url="https://api.example.com/v1",
        model="gpt-4o-mini",
        allow_remote=True,
    )
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                200,
                json={"choices": [{"message": {"role": "assistant", "content": "remote ok"}}]},
            )
        )
    ) as client:
        reply = chat_completion(cfg, [ChatMessage(role="user", content="ping")], client=client)

    assert reply == "remote ok"


def test_chat_completion_raises_llm_error_on_http_redirect_and_bad_payloads() -> None:
    cfg = LlmConfig(base_url="http://127.0.0.1:11434/v1", model="qwen2.5:14b")
    msg = [ChatMessage(role="user", content="ping")]

    # HTTP 502 error
    with (
        httpx.Client(
            transport=httpx.MockTransport(lambda _req: httpx.Response(502, text="Bad Gateway"))
        ) as client,
        pytest.raises(LlmError, match="502"),
    ):
        chat_completion(cfg, msg, client=client)

    # Unexpected redirect (prevents private-to-public redirect bypass)
    with (
        httpx.Client(
            transport=httpx.MockTransport(
                lambda _req: httpx.Response(302, headers={"Location": "https://api.example.com/v1"})
            )
        ) as client,
        pytest.raises(LlmError, match="redirect"),
    ):
        chat_completion(cfg, msg, client=client)

    # Non-JSON response
    with (
        httpx.Client(
            transport=httpx.MockTransport(
                lambda _req: httpx.Response(200, text="<html>oops</html>")
            )
        ) as client,
        pytest.raises(LlmError, match="non-JSON"),
    ):
        chat_completion(cfg, msg, client=client)

    # Empty choices / missing content
    for bad_body in ({}, {"choices": []}, {"choices": [{"message": {"content": "   "}}]}):
        with (
            httpx.Client(
                transport=httpx.MockTransport(lambda _req, b=bad_body: httpx.Response(200, json=b))
            ) as client,
            pytest.raises(LlmError, match="Unexpected LLM response"),
        ):
            chat_completion(cfg, msg, client=client)


def test_chat_completion_rejects_empty_messages() -> None:
    cfg = LlmConfig(base_url="http://127.0.0.1:11434/v1", model="qwen2.5:14b")
    with pytest.raises(ValueError, match="at least one message"):
        chat_completion(cfg, [])
