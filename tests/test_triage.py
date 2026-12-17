"""Offline unit tests for LLM posting triage, json-repair fallback, and profile synthesis."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest

from jobhunt.filters import save_postings_cache
from jobhunt.models import Interaction, JobPosting
from jobhunt.synthesize import (
    build_synthesis_messages,
    run_synthesize,
    select_recent_interactions,
)
from jobhunt.triage import (
    parse_triage_response,
    render_triage_brief,
    run_triage,
    triage_brief_path,
)


def _posting(
    posting_id: str,
    *,
    company_id: str = "incom-corp",
    title: str = "Senior Starship Operations Engineer",
    location: str = "Coruscant",
    department: str = "Flight Operations",
    description: str = "Maintain starfighter diagnostics and hangar runbooks.",
) -> JobPosting:
    return JobPosting(
        company_id=company_id,
        posting_id=posting_id,
        title=title,
        location=location,
        url=f"https://{company_id}.example/jobs/{posting_id}",
        department=department,
        fetched_at=datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
        description=description,
    )


def _configure_local_llm(data_dir: Path, *, base_url: str = "http://127.0.0.1:11434/v1") -> None:
    cfg_path = data_dir / "config.yaml"
    base_cfg = cfg_path.read_text(encoding="utf-8")
    cfg_path.write_text(
        base_cfg + f"\nllm:\n  base_url: {base_url}\n  model: qwen2.5:14b\n",
        encoding="utf-8",
    )


def _llm_ok(content: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={"choices": [{"message": {"role": "assistant", "content": content}}]},
    )


def test_triage_brief_path_sanitizes_ids(tmp_path: Path) -> None:
    normal = _posting("gh-101", company_id="incom-corp")
    assert triage_brief_path(tmp_path, normal) == tmp_path / "triage" / "incom-corp__gh-101.md"

    tricky = _posting("https://bespin.example/jobs/../../ash-1", company_id="../bespin/energy")
    path = triage_brief_path(tmp_path, tricky)
    assert path.parent == tmp_path / "triage"
    assert ".." not in path.name
    assert "/" not in path.name


def test_parse_triage_response_handles_valid_repaired_and_raw_fallback() -> None:
    valid_json = json.dumps(
        {
            "summary": "Hands-on fleet operations role matching Core Worlds location preference.",
            "green_flags": ["Documented hangar runbooks"],
            "red_flags": ["Unclear on-call cadence"],
            "unknowns": ["Team size"],
            "interview_questions": ["How are postmortems run?"],
        }
    )
    parsed = parse_triage_response(valid_json, company_id="incom-corp", posting_id="gh-1")
    assert parsed is not None
    assert parsed.company_id == "incom-corp"
    assert parsed.posting_id == "gh-1"
    assert parsed.green_flags == ["Documented hangar runbooks"]

    # Fenced JSON with trailing commas and surrounding commentary is salvaged via json-repair.
    malformed = (
        "Here is the evaluation:\n"
        "```json\n"
        "{\n"
        '  "summary": "Strong systems ownership with clear release cadence.",\n'
        '  "green_flags": ["Small team",],\n'
        '  "red_flags": [],\n'
        '  "unknowns": ["Relocation support",],\n'
        '  "interview_questions": ["What does on-call look like?",],\n'
        "}\n"
        "```\n"
    )
    salvaged = parse_triage_response(malformed, company_id="bespin-energy", posting_id="ash-1")
    assert salvaged is not None
    assert salvaged.company_id == "bespin-energy"
    assert salvaged.green_flags == ["Small team"]
    assert salvaged.unknowns == ["Relocation support"]

    # Non-JSON prose returns None so the caller falls back to raw Markdown output.
    assert (
        parse_triage_response(
            "Overall this looks like a strong operational engineering role.",
            company_id="incom-corp",
            posting_id="gh-2",
        )
        is None
    )

    # Empty summary or unexpected keys fail strict TriageResult validation.
    assert (
        parse_triage_response('{"summary": "   "}', company_id="incom-corp", posting_id="gh-3")
        is None
    )
    assert (
        parse_triage_response(
            '{"summary": "Good fit", "unexpected_score": 99}',
            company_id="incom-corp",
            posting_id="gh-4",
        )
        is None
    )


def test_render_triage_brief_structured_and_fallback() -> None:
    posting = _posting("gh-101")
    parsed = parse_triage_response(
        json.dumps(
            {
                "summary": "Strong fit for starfighter operations.",
                "green_flags": ["Practical hangar testing"],
                "red_flags": [],
                "unknowns": ["On-call rotation"],
                "interview_questions": ["How are incidents reviewed?"],
            }
        ),
        company_id=posting.company_id,
        posting_id=posting.posting_id,
    )
    assert parsed is not None
    structured = render_triage_brief(posting, parsed)
    assert "# Senior Starship Operations Engineer" in structured
    assert "## Summary" in structured
    assert "- Practical hangar testing" in structured
    assert "## Red flags\n\n- None noted." in structured
    assert "## Suggested interview questions" in structured

    fallback = render_triage_brief(posting, None, raw_response="Free-form model assessment.")
    assert "## Raw LLM response" in fallback
    assert "Free-form model assessment." in fallback


def test_run_triage_caches_skips_forces_limits_and_isolates_errors(examples_copy: Path) -> None:
    _configure_local_llm(examples_copy)
    postings = [
        _posting("gh-1", title="Flight Operations Engineer"),
        _posting("gh-2", title="Broken Endpoint Role"),
        _posting("gh-3", title="Droid Systems Engineer"),
    ]
    save_postings_cache(examples_copy / "cache" / "postings.json", postings)

    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        user_msg = body["messages"][1]["content"]
        calls.append(user_msg)
        if "gh-2" in user_msg:
            return httpx.Response(503, text="Model overloaded")
        if "gh-3" in user_msg:
            return _llm_ok("Plain prose fallback with no JSON object.")
        return _llm_ok(
            '```json\n{"summary": "Great fit for operations.", "green_flags": ["Runbooks"],}\n```'
        )

    # First run with limit=2 attempts gh-1 (ok) and gh-2 (503 error); gh-3 is left for later.
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        first = run_triage(examples_copy, limit=2, client=client)

    assert len(calls) == 2
    assert first.skipped_count == 0
    assert len(first.outcomes) == 1
    assert first.outcomes[0].posting.posting_id == "gh-1"
    assert first.outcomes[0].used_fallback is False
    assert first.outcomes[0].brief_path.is_file()
    assert len(first.errors) == 1
    assert first.errors[0].posting_id == "gh-2"
    assert "503" in first.errors[0].message

    # Second run skips cached gh-1, retries gh-2 (still fails), and triages gh-3 via raw fallback.
    calls.clear()
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        second = run_triage(examples_copy, client=client)

    assert second.skipped_count == 1
    assert len(calls) == 2
    assert len(second.outcomes) == 1
    assert second.outcomes[0].posting.posting_id == "gh-3"
    assert second.outcomes[0].used_fallback is True
    raw_brief = second.outcomes[0].brief_path.read_text(encoding="utf-8")
    assert "Plain prose fallback with no JSON object." in raw_brief
    assert len(second.errors) == 1

    # Third run with --force re-triages gh-1 even though its brief already exists.
    calls.clear()
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        forced = run_triage(examples_copy, limit=1, force=True, client=client)

    assert forced.skipped_count == 0
    assert len(calls) == 1
    assert forced.outcomes[0].posting.posting_id == "gh-1"


def test_run_triage_requires_llm_config_and_profile(examples_copy: Path) -> None:
    with pytest.raises(ValueError, match="No llm section configured"):
        run_triage(examples_copy)

    _configure_local_llm(examples_copy)
    (examples_copy / "profile.md").unlink()
    with pytest.raises(FileNotFoundError, match="profile.md"):
        run_triage(examples_copy)


def test_select_recent_interactions_respects_iso_week_window() -> None:
    interactions = [
        Interaction(date=date(2026, 12, 20), kind="outreach", summary="Too old (W51)."),
        Interaction(date=date(2026, 12, 21), kind="call", summary="Monday of W52."),
        Interaction(date=date(2027, 1, 5), kind="interview", summary="Tuesday of W01."),
        Interaction(date=date(2026, 12, 28), kind="coffee-chat", summary="Monday of W53."),
    ]
    # as_of=2027-01-06 (W01); weeks=2 covers W53 (2026-12-28..2027-01-03) and W01 (2027-01-04..10).
    selected = select_recent_interactions(interactions, weeks=2, as_of=date(2027, 1, 6))
    assert [item.date for item in selected] == [date(2026, 12, 28), date(2027, 1, 5)]

    with pytest.raises(ValueError, match="at least 1"):
        select_recent_interactions(interactions, weeks=0)


def test_run_synthesize_builds_prompt_and_never_modifies_profile(examples_copy: Path) -> None:
    _configure_local_llm(examples_copy)
    profile_path = examples_copy / "profile.md"
    before_profile = profile_path.read_text(encoding="utf-8")
    captured_messages: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_messages.extend(body["messages"])
        return _llm_ok("## Suggested updates\n\n- Add fault-tolerance architecture to Priorities.")

    # examples/interactions.yaml has 4 entries in W50..W51 for as_of=2026-12-16 and weeks=2.
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = run_synthesize(examples_copy, weeks=2, as_of=date(2026, 12, 16), client=client)

    assert result.weeks == 2
    assert result.interaction_count == 4
    assert "Suggested updates" in result.markdown
    assert profile_path.read_text(encoding="utf-8") == before_profile
    assert len(captured_messages) == 2
    assert "Wedge Antilles" in captured_messages[1]["content"]
    assert "Rubric signal:" in captured_messages[1]["content"]
    assert "Fictional candidate profile" in captured_messages[1]["content"]


def test_run_synthesize_skips_llm_when_no_recent_interactions(examples_copy: Path) -> None:
    _configure_local_llm(examples_copy)
    called = False

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return _llm_ok("should not be called")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = run_synthesize(examples_copy, weeks=2, as_of=date(2027, 6, 1), client=client)

    assert called is False
    assert result.interaction_count == 0
    assert result.markdown == ""


def test_build_synthesis_messages_includes_optional_fields() -> None:
    messages = build_synthesis_messages(
        "# Profile\n- Prefer small teams.",
        [
            Interaction(
                date=date(2026, 12, 15),
                kind="call",
                company_id="incom-corp",
                lead_id="incom-fleet-ops-2026",
                person="Wedge Antilles",
                summary="Discussed release cadence.",
                rubric_signal="Green flag on blameless postmortems.",
            )
        ],
    )
    assert len(messages) == 2
    assert "company=incom-corp" in messages[1].content
    assert "lead=incom-fleet-ops-2026" in messages[1].content
    assert "person=Wedge Antilles" in messages[1].content
    assert "Green flag on blameless postmortems." in messages[1].content
