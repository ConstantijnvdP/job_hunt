"""OpenAI-compatible LLM HTTP client with private-network host guardrails."""

from __future__ import annotations

import os
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Literal

import httpx

from jobhunt.models import HostResolver, LlmConfig, validate_llm_host

ChatRole = Literal["system", "user", "assistant"]


class LlmError(RuntimeError):
    """Raised when an LLM request fails or returns an unexpected response payload."""


@dataclass(frozen=True)
class ChatMessage:
    """Single chat message sent to an OpenAI-compatible `/chat/completions` endpoint."""

    role: ChatRole
    content: str


@contextmanager
def _managed_llm_client(
    client: httpx.Client | None,
    timeout: float,
) -> Iterator[httpx.Client]:
    """Yield an injected `httpx.Client` or open a temporary one with redirects disabled.

    Disabling automatic redirects prevents a private-LAN endpoint from redirecting
    requests to a public host after `validate_llm_host` succeeds.
    """
    if client is not None:
        yield client
        return
    with httpx.Client(timeout=timeout, follow_redirects=False) as managed:
        yield managed


def resolve_api_key(llm: LlmConfig) -> str | None:
    """Resolve an optional bearer token from the environment variable named in `llm.api_key_env`.

    Returns `None` when `api_key_env` is blank. Never reads secrets from YAML.

    Raises:
        ValueError: If `api_key_env` is set to a variable name that is unset or blank.
    """
    env_name = llm.api_key_env.strip()
    if not env_name:
        return None
    token = os.environ.get(env_name, "").strip()
    if not token:
        raise ValueError(
            f"LLM api_key_env '{env_name}' is not set or is empty in the environment"
        )
    return token


def chat_completion(
    llm: LlmConfig,
    messages: Sequence[ChatMessage],
    *,
    temperature: float = 0.2,
    client: httpx.Client | None = None,
    resolver: HostResolver | None = None,
) -> str:
    """Send a chat completion request to `POST {base_url}/chat/completions`.

    Enforces `validate_llm_host(llm, resolver=resolver)` before every request and
    injects an optional bearer token via `resolve_api_key(llm)`.

    Raises:
        ValueError: If `llm.base_url` violates host policy, `api_key_env` is unset,
            or `messages` is empty.
        LlmError: If the HTTP request fails or the response lacks message content.
    """
    validate_llm_host(llm, resolver=resolver)
    api_key = resolve_api_key(llm)
    if not messages:
        raise ValueError("chat_completion requires at least one message")

    url = f"{llm.base_url.rstrip('/')}/chat/completions"
    headers: dict[str, str] = {"Content-Type": "application/json"}
    if api_key is not None:
        headers["Authorization"] = f"Bearer {api_key}"

    payload = {
        "model": llm.model,
        "messages": [{"role": msg.role, "content": msg.content} for msg in messages],
        "temperature": temperature,
    }
    timeout = float(llm.timeout_seconds)

    try:
        with _managed_llm_client(client, timeout) as http:
            response = http.post(url, json=payload, headers=headers, timeout=timeout)
            if response.is_redirect:
                raise LlmError(
                    f"LLM endpoint returned an unexpected redirect ({response.status_code})"
                )
            response.raise_for_status()
    except httpx.HTTPError as exc:
        raise LlmError(f"LLM request to {url} failed: {exc}") from exc

    try:
        data = response.json()
    except ValueError as exc:
        raise LlmError(f"LLM endpoint returned non-JSON response: {exc}") from exc

    if not isinstance(data, dict):
        raise LlmError("Unexpected LLM response: root payload must be a JSON object")

    choices = data.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise LlmError("Unexpected LLM response: missing non-empty 'choices' list")

    message = choices[0].get("message")
    if not isinstance(message, dict):
        raise LlmError("Unexpected LLM response: missing 'message' object in first choice")

    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise LlmError("Unexpected LLM response: missing non-empty message content")

    return content.strip()
