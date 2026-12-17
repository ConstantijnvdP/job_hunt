"""Optional LLM-assisted triage of cached ATS postings against `profile.md`."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import httpx

from jobhunt.llm import ChatMessage
from jobhunt.models import HostResolver, JobPosting, LlmConfig, TriageResult

TRIAGE_SYSTEM_PROMPT = """\
You evaluate a job posting against a candidate's search rubric (`profile.md`).
Respond with a single JSON object and no extra prose, using exactly these keys:
- "summary": concise 2-3 sentence overview of the role and overall fit.
- "green_flags": list of specific positive signals grounded in the posting and profile.
- "red_flags": list of specific risks, mismatches, or concerns grounded in the posting.
- "unknowns": list of important missing details not answered by the posting.
- "interview_questions": list of concrete questions to probe the unknowns and risks.

Keep each bullet short and factual. Do not invent facts absent from the posting.
"""


@dataclass(frozen=True)
class TriageError:
    """Isolated failure captured while triaging a single cached posting."""

    company_id: str
    posting_id: str
    title: str
    message: str


@dataclass(frozen=True)
class TriageOutcome:
    """Result for one posting processed by `run_triage`."""

    posting: JobPosting
    brief_path: Path
    parsed: TriageResult | None
    used_fallback: bool
    skipped: bool = False


@dataclass(frozen=True)
class TriageBatchResult:
    """Aggregate summary returned by `run_triage`."""

    outcomes: list[TriageOutcome]
    errors: list[TriageError]
    skipped_count: int


def triage_brief_path(cache_dir: Path, posting: JobPosting) -> Path:
    """Return the cache path `<cache_dir>/triage/<company_id>__<posting_id>.md`.

    Sanitizes path separators and unsafe filename characters in IDs.
    """
    raise NotImplementedError("Implemented in Phase 2 Task 3")


def build_triage_messages(posting: JobPosting, profile_text: str) -> list[ChatMessage]:
    """Build system and user chat messages for triaging a single job posting."""
    raise NotImplementedError("Implemented in Phase 2 Task 3")


def parse_triage_response(
    raw_text: str,
    *,
    company_id: str,
    posting_id: str,
) -> TriageResult | None:
    """Parse an LLM response into `TriageResult`, repairing imperfect JSON with `json-repair`.

    Returns `None` when the output cannot be salvaged into a valid `TriageResult`,
    signaling the caller to write a raw-text fallback brief.
    """
    raise NotImplementedError("Implemented in Phase 2 Task 3")


def render_triage_brief(
    posting: JobPosting,
    result: TriageResult | None,
    *,
    raw_response: str = "",
) -> str:
    """Render a Markdown triage brief from a `TriageResult` or raw LLM fallback text."""
    raise NotImplementedError("Implemented in Phase 2 Task 3")


def triage_posting(
    posting: JobPosting,
    profile_text: str,
    llm: LlmConfig,
    *,
    client: httpx.Client | None = None,
    resolver: HostResolver | None = None,
) -> tuple[TriageResult | None, str]:
    """Call the configured LLM for one posting and return `(parsed_or_none, raw_text)`."""
    raise NotImplementedError("Implemented in Phase 2 Task 3")


def run_triage(
    data_dir: Path,
    *,
    limit: int | None = None,
    force: bool = False,
    client: httpx.Client | None = None,
    resolver: HostResolver | None = None,
) -> TriageBatchResult:
    """Triage cached postings against `profile.md` and write Markdown briefs atomically.

    Skips postings that already have a brief under `<data-dir>/cache/triage/` unless
    `force` is True. When `limit` is set, caps the number of newly triaged postings
    in this run. Isolates per-posting LLM errors into `TriageBatchResult.errors` and
    continues through remaining postings.

    Raises:
        ValueError: If `config.llm` is not configured, host policy fails, `api_key_env`
            is missing, or `limit` is less than 1.
        FileNotFoundError: If required tracker files or `profile.md` are missing.
    """
    raise NotImplementedError("Implemented in Phase 2 Task 3")
