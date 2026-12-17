"""Optional LLM synthesis of recent interaction logs into candidate `profile.md` updates."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import httpx

from jobhunt.llm import ChatMessage, chat_completion, resolve_api_key
from jobhunt.models import HostResolver, Interaction, load_datastore, validate_llm_host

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
    if weeks < 1:
        raise ValueError("weeks must be at least 1")

    today = as_of if as_of is not None else date.today()
    current_monday = today - timedelta(days=today.weekday())
    window_start = current_monday - timedelta(weeks=weeks - 1)
    window_end = current_monday + timedelta(days=6)

    recent = [
        item for item in interactions if window_start <= item.date <= window_end
    ]
    recent.sort(key=lambda item: item.date)
    return recent


def _format_interaction_line(item: Interaction) -> str:
    """Render one interaction entry cleanly for the synthesis prompt."""
    parts = [item.date.isoformat(), item.kind]
    if item.company_id:
        parts.append(f"company={item.company_id}")
    if item.lead_id:
        parts.append(f"lead={item.lead_id}")
    if item.person:
        parts.append(f"person={item.person}")
    line = f"- {' | '.join(parts)}: {item.summary.strip()}"
    if item.rubric_signal and item.rubric_signal.strip():
        line += f"\n  Rubric signal: {item.rubric_signal.strip()}"
    return line


def build_synthesis_messages(
    profile_text: str,
    interactions: list[Interaction],
) -> list[ChatMessage]:
    """Build system and user chat messages for drafting candidate `profile.md` updates."""
    formatted_log = "\n".join(_format_interaction_line(item) for item in interactions)
    user_content = (
        "## Current profile (profile.md)\n\n"
        f"{profile_text.strip()}\n\n"
        f"## Recent interactions ({len(interactions)})\n\n"
        f"{formatted_log}"
    )
    return [
        ChatMessage(role="system", content=SYNTHESIZE_SYSTEM_PROMPT),
        ChatMessage(role="user", content=user_content),
    ]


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
    if weeks < 1:
        raise ValueError("weeks must be at least 1")

    store = load_datastore(data_dir, resolver=resolver)
    if store.config.llm is None:
        raise ValueError("No llm section configured in config.yaml")

    llm_cfg = store.config.llm
    validate_llm_host(llm_cfg, resolver=resolver)
    resolve_api_key(llm_cfg)

    profile_path = data_dir / "profile.md"
    if not profile_path.is_file():
        raise FileNotFoundError(f"Required profile file not found: {profile_path}")
    profile_text = profile_path.read_text(encoding="utf-8")

    recent = select_recent_interactions(store.interactions, weeks=weeks, as_of=as_of)
    if not recent:
        return SynthesisResult(weeks=weeks, interaction_count=0, markdown="")

    messages = build_synthesis_messages(profile_text, recent)
    markdown = chat_completion(llm_cfg, messages, client=client, resolver=resolver)
    return SynthesisResult(
        weeks=weeks,
        interaction_count=len(recent),
        markdown=markdown,
    )
