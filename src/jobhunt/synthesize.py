"""Optional LLM synthesis of recent interaction logs into candidate `profile.md` updates."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import httpx

from jobhunt.llm import ChatMessage
from jobhunt.models import HostResolver, Interaction

SYNTHESIZE_SYSTEM_PROMPT = """\
You review a candidate's current search rubric (`profile.md`) alongside recent
job-search interaction notes and rubric signals.
Propose concise Markdown updates to `profile.md` grouped by section (for example:
Priorities, Green flags, Red flags, Questions to probe in interviews, Framing notes).

Only suggest additions or refinements supported by the interaction log.
Do not rewrite unchanged sections, and clearly cite which interaction(s) motivate each suggestion.
"""


@dataclass(frozen=True)
class SynthesisResult:
    """Non-destructive candidate `profile.md` update suggestions produced by `run_synthesize`."""

    weeks: int
    interaction_count: int
    markdown: str


def select_recent_interactions(
    interactions: list[Interaction],
    *,
    weeks: int = 4,
    as_of: date | None = None,
) -> list[Interaction]:
    """Return interactions falling within the last `weeks` ISO weeks, sorted by date.

    Uses the same Monday-anchored ISO-week window as `reporting.compute_weekly_cadence`.

    Raises:
        ValueError: If `weeks` is less than 1.
    """
    raise NotImplementedError("Implemented in Phase 2 Task 3")


def build_synthesis_messages(
    profile_text: str,
    interactions: list[Interaction],
) -> list[ChatMessage]:
    """Build system and user chat messages for drafting candidate `profile.md` updates."""
    raise NotImplementedError("Implemented in Phase 2 Task 3")


def run_synthesize(
    data_dir: Path,
    *,
    weeks: int = 4,
    as_of: date | None = None,
    client: httpx.Client | None = None,
    resolver: HostResolver | None = None,
) -> SynthesisResult:
    """Draft candidate `profile.md` updates from recent interactions without editing `profile.md`.

    Skips calling the LLM when no interactions fall inside the requested window,
    returning `SynthesisResult(weeks=weeks, interaction_count=0, markdown="")`.

    Raises:
        ValueError: If `config.llm` is not configured, host policy fails, `api_key_env`
            is missing, or `weeks` is less than 1.
        FileNotFoundError: If required tracker files or `profile.md` are missing.
    """
    raise NotImplementedError("Implemented in Phase 2 Task 3")
