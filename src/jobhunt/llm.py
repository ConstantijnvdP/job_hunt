"""OpenAI-compatible LLM HTTP client with private-network host guardrails."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import httpx

from jobhunt.models import HostResolver, LlmConfig

ChatRole = Literal["system", "user", "assistant"]


class LlmError(RuntimeError):
    """Raised when an LLM request fails or returns an unexpected response payload."""


@dataclass(frozen=True)
class ChatMessage:
    """Single chat message sent to an OpenAI-compatible `/chat/completions` endpoint."""

    role: ChatRole
    content: str


def resolve_api_key(llm: LlmConfig) -> str | None:
    """Resolve an optional bearer token from the environment variable named in `llm.api_key_env`.

    Returns `None` when `api_key_env` is blank. Never reads secrets from YAML.

    Raises:
        ValueError: If `api_key_env` is set to a variable name that is unset or blank.
    """
    raise NotImplementedError("Implemented in Phase 2 Task 3")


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
        ValueError: If `llm.base_url` violates host policy or `api_key_env` is unset.
        LlmError: If the HTTP request fails or the response lacks message content.
    """
    raise NotImplementedError("Implemented in Phase 2 Task 3")
