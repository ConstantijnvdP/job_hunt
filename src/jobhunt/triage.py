"""Optional LLM-assisted triage of cached ATS postings against `profile.md`."""

from __future__ import annotations

import os
import re
import tempfile
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path

import httpx
import json_repair
from pydantic import ValidationError

from jobhunt.filters import load_postings_cache
from jobhunt.llm import ChatMessage, LlmError, chat_completion, resolve_api_key
from jobhunt.models import (
    HostResolver,
    JobPosting,
    LlmConfig,
    TriageResult,
    load_datastore,
    validate_llm_host,
)

_SAFE_ID_RE = re.compile(r"[^A-Za-z0-9_-]+")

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


@dataclass(frozen=True)
class TriageBatchResult:
    """Aggregate summary returned by `run_triage`."""

    outcomes: list[TriageOutcome]
    errors: list[TriageError]
    skipped_count: int


def _sanitize_id(raw: str, fallback: str) -> str:
    """Convert an arbitrary identifier into a safe filename component."""
    cleaned = _SAFE_ID_RE.sub("_", raw.strip()).strip("_")
    return cleaned or fallback


def _write_text_atomic(target: Path, content: str) -> None:
    """Write UTF-8 text to `target` atomically via a temporary file in the same directory."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target.parent,
            prefix=f".{target.stem}-",
            suffix=".md.tmp",
            delete=False,
        ) as tmp_file:
            tmp_path = Path(tmp_file.name)
            tmp_file.write(content)
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink()
        raise


def _render_bullets(items: list[str]) -> str:
    """Format a list of bullet strings or a clean placeholder when empty."""
    lines = [f"- {item.strip()}" for item in items if item.strip()]
    return "\n".join(lines) if lines else "- None noted."


def triage_brief_path(cache_dir: Path, posting: JobPosting) -> Path:
    """Return the cache path `<cache_dir>/triage/<company_id>__<posting_id>.md`.

    Sanitizes path separators and unsafe filename characters in IDs.
    """
    company_part = _sanitize_id(posting.company_id, "company")
    posting_part = _sanitize_id(posting.posting_id, "posting")
    return cache_dir / "triage" / f"{company_part}__{posting_part}.md"


def build_triage_messages(posting: JobPosting, profile_text: str) -> list[ChatMessage]:
    """Build system and user chat messages for triaging a single job posting."""
    meta_lines = [
        f"- Company ID: {posting.company_id}",
        f"- Posting ID: {posting.posting_id}",
        f"- Title: {posting.title}",
        f"- Location: {posting.location or 'Unknown'}",
    ]
    if posting.department.strip():
        meta_lines.append(f"- Department: {posting.department.strip()}")
    meta_lines.append(f"- URL: {posting.url}")

    description = posting.description.strip() or "(no description provided)"
    user_content = (
        "## Candidate profile (profile.md)\n\n"
        f"{profile_text.strip()}\n\n"
        "## Job posting\n\n"
        f"{'\n'.join(meta_lines)}\n\n"
        "### Description\n\n"
        f"{description}"
    )
    return [
        ChatMessage(role="system", content=TRIAGE_SYSTEM_PROMPT),
        ChatMessage(role="user", content=user_content),
    ]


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
    if not raw_text.strip():
        return None
    try:
        repaired = json_repair.repair_json(raw_text, return_objects=True)
    except Exception:
        return None
    if not isinstance(repaired, dict):
        return None

    candidate = {
        **repaired,
        "company_id": company_id,
        "posting_id": posting_id,
    }
    try:
        result = TriageResult.model_validate(candidate)
    except ValidationError:
        return None

    if not result.summary.strip():
        return None
    return result


def render_triage_brief(
    posting: JobPosting,
    result: TriageResult | None,
    *,
    raw_response: str = "",
) -> str:
    """Render a Markdown triage brief from a `TriageResult` or raw LLM fallback text."""
    header_lines = [
        f"# {posting.title}",
        "",
        f"- Company: `{posting.company_id}`",
        f"- Posting ID: `{posting.posting_id}`",
        f"- Location: {posting.location or 'Unknown'}",
    ]
    if posting.department.strip():
        header_lines.append(f"- Department: {posting.department.strip()}")
    header_lines.append(f"- URL: {posting.url}")

    if result is not None:
        sections = [
            "\n".join(header_lines),
            f"## Summary\n\n{result.summary.strip()}",
            f"## Green flags\n\n{_render_bullets(result.green_flags)}",
            f"## Red flags\n\n{_render_bullets(result.red_flags)}",
            f"## Unknowns\n\n{_render_bullets(result.unknowns)}",
            f"## Suggested interview questions\n\n{_render_bullets(result.interview_questions)}",
        ]
    else:
        preserved = raw_response.strip() or "(empty response)"
        sections = [
            "\n".join(header_lines),
            (
                "## Raw LLM response\n\n"
                "Structured JSON triage output could not be parsed; "
                "raw model output is preserved below.\n\n"
                f"{preserved}"
            ),
        ]

    return "\n\n".join(sections) + "\n"


def triage_posting(
    posting: JobPosting,
    profile_text: str,
    llm: LlmConfig,
    *,
    client: httpx.Client | None = None,
    resolver: HostResolver | None = None,
) -> tuple[TriageResult | None, str]:
    """Call the configured LLM for one posting and return `(parsed_or_none, raw_text)`."""
    messages = build_triage_messages(posting, profile_text)
    raw_text = chat_completion(llm, messages, client=client, resolver=resolver)
    parsed = parse_triage_response(
        raw_text,
        company_id=posting.company_id,
        posting_id=posting.posting_id,
    )
    return parsed, raw_text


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
    `force` is True. When `limit` is set, caps the number of newly attempted postings
    in this run. Isolates per-posting LLM errors into `TriageBatchResult.errors` and
    continues through remaining postings.

    Raises:
        ValueError: If `config.llm` is not configured, host policy fails, `api_key_env`
            is missing, or `limit` is less than 1.
        FileNotFoundError: If required tracker files or `profile.md` are missing.
    """
    if limit is not None and limit < 1:
        raise ValueError("limit must be at least 1")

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

    cache_dir = data_dir / "cache"
    postings = load_postings_cache(cache_dir / "postings.json")

    outcomes: list[TriageOutcome] = []
    errors: list[TriageError] = []
    skipped_count = 0
    attempted = 0

    client_ctx = (
        nullcontext(client)
        if client is not None
        else httpx.Client(timeout=float(llm_cfg.timeout_seconds), follow_redirects=False)
    )
    with client_ctx as http:
        for posting in postings:
            brief_path = triage_brief_path(cache_dir, posting)
            if not force and brief_path.is_file():
                skipped_count += 1
                continue

            if limit is not None and attempted >= limit:
                break

            attempted += 1
            try:
                parsed, raw_text = triage_posting(
                    posting,
                    profile_text,
                    llm_cfg,
                    client=http,
                    resolver=resolver,
                )
            except (LlmError, httpx.HTTPError) as exc:
                errors.append(
                    TriageError(
                        company_id=posting.company_id,
                        posting_id=posting.posting_id,
                        title=posting.title,
                        message=str(exc),
                    )
                )
                continue

            markdown = render_triage_brief(posting, parsed, raw_response=raw_text)
            _write_text_atomic(brief_path, markdown)
            outcomes.append(
                TriageOutcome(
                    posting=posting,
                    brief_path=brief_path,
                    parsed=parsed,
                    used_fallback=parsed is None,
                )
            )

    return TriageBatchResult(
        outcomes=outcomes,
        errors=errors,
        skipped_count=skipped_count,
    )
