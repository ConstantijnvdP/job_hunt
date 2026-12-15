"""Offline unit tests for Greenhouse, Lever, and Ashby ATS board fetchers."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest

from jobhunt.ats import (
    fetch_all_boards,
    fetch_ashby,
    fetch_greenhouse,
    fetch_lever,
    html_to_markdown,
)
from jobhunt.models import AtsConfig, Company


def _make_company(
    company_id: str,
    provider: str | None = None,
    board: str | None = None,
) -> Company:
    ats = AtsConfig(provider=provider, board=board) if provider and board else None
    return Company(
        id=company_id,
        name=company_id.title(),
        sector="aerospace",
        size="50-200",
        priority="high",
        careers_url=f"https://{company_id}.example/careers",
        ats=ats,
    )


def test_html_to_markdown_unescapes_greenhouse_and_preserves_lists() -> None:
    encoded = (
        "&lt;h2&gt;Role&lt;/h2&gt;"
        "&lt;p&gt;Operate &lt;strong&gt;T-65&lt;/strong&gt; telemetry.&lt;/p&gt;"
        "&lt;ul&gt;&lt;li&gt;Maintain hangars&lt;/li&gt;&lt;li&gt;Review logs&lt;/li&gt;&lt;/ul&gt;"
        "&lt;script&gt;alert('x')&lt;/script&gt;"
    )
    rendered = html_to_markdown(encoded)
    assert "## Role" in rendered
    assert "**T-65**" in rendered
    assert "- Maintain hangars" in rendered
    assert "- Review logs" in rendered
    assert "alert" not in rendered


def test_fetch_greenhouse_normalizes_payload() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/boards/incom-corp/jobs"
        assert request.url.params.get("content") == "true"
        return httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "id": 4201,
                        "title": "Senior Starship Operations Engineer",
                        "location": {"name": "Coruscant"},
                        "absolute_url": "https://incom.example/jobs/4201",
                        "departments": [{"name": "Flight Operations"}],
                        "updated_at": "2026-12-10T15:30:00Z",
                        "content": "&lt;p&gt;Keep starfighters flying.&lt;/p&gt;",
                    }
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        postings = fetch_greenhouse("incom-corp", "incom-corp", client=client)

    assert len(postings) == 1
    job = postings[0]
    assert job.company_id == "incom-corp"
    assert job.posting_id == "4201"
    assert job.title == "Senior Starship Operations Engineer"
    assert job.location == "Coruscant"
    assert job.department == "Flight Operations"
    assert job.updated_at == datetime(2026, 12, 10, 15, 30, tzinfo=UTC)
    assert job.description == "Keep starfighters flying."


def test_fetch_lever_combines_plain_and_list_sections() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v0/postings/mon-calamari-shipyards"
        assert request.url.params.get("mode") == "json"
        return httpx.Response(
            200,
            json=[
                {
                    "id": "lev-99",
                    "text": "Staff Droid Systems Engineer",
                    "categories": {"location": "Naboo", "team": "Cruiser Systems"},
                    "hostedUrl": "https://moncal.example/jobs/lev-99",
                    "createdAt": 1765411200000,
                    "descriptionPlain": "Build diagnostics for cruiser fleets.",
                    "lists": [
                        {
                            "text": "Requirements",
                            "content": "<ul><li>Embedded telemetry</li><li>Runbooks</li></ul>",
                        }
                    ],
                    "additionalPlain": "Hybrid schedule on Naboo.",
                }
            ],
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        postings = fetch_lever("mon-calamari-shipyards", "mon-calamari-shipyards", client=client)

    assert len(postings) == 1
    job = postings[0]
    assert job.posting_id == "lev-99"
    assert job.department == "Cruiser Systems"
    assert job.updated_at == datetime.fromtimestamp(1765411200, tz=UTC)
    assert "Build diagnostics for cruiser fleets." in job.description
    assert "## Requirements" in job.description
    assert "- Embedded telemetry" in job.description
    assert "Hybrid schedule on Naboo." in job.description


def test_fetch_ashby_uses_plain_or_html_fallback() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/posting-api/job-board/bespin-energy"
        return httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "id": "ash-1",
                        "title": "Cloud Platform Operations Engineer",
                        "location": "Cloud City",
                        "jobUrl": "https://bespin.example/jobs/ash-1",
                        "department": "Platform",
                        "publishedAt": "2026-12-12T08:00:00Z",
                        "descriptionPlain": "Operate extraction telemetry.",
                    },
                    {
                        "id": "ash-2",
                        "title": "Fleet Navigation Engineer",
                        "location": "Bespin",
                        "jobUrl": "https://bespin.example/jobs/ash-2",
                        "team": "Navigation",
                        "descriptionPlain": "",
                        "descriptionHtml": "<p>Design <em>orbital</em> routing.</p>",
                    },
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        postings = fetch_ashby("bespin-energy", "bespin-energy", client=client)

    assert len(postings) == 2
    assert postings[0].description == "Operate extraction telemetry."
    assert postings[1].department == "Navigation"
    assert "*orbital*" in postings[1].description


def test_fetch_all_boards_isolates_per_company_failures() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "broken-board" in str(request.url):
            return httpx.Response(503, text="Service Unavailable")
        return httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "id": "ok-1",
                        "title": "Fleet Logistics Engineer",
                        "location": {"name": "Corellia"},
                        "absolute_url": "https://incom.example/jobs/ok-1",
                        "departments": [],
                        "content": "<p>Coordinate depots.</p>",
                    }
                ]
            },
        )

    companies = [
        _make_company("incom-corp", "greenhouse", "incom-corp"),
        _make_company("broken-corp", "lever", "broken-board"),
        _make_company("kuat-drive-yards"),  # no ATS configured
    ]
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        postings, errors = fetch_all_boards(companies, client=client)

    assert [p.posting_id for p in postings] == ["ok-1"]
    assert len(errors) == 1
    assert errors[0].company_id == "broken-corp"
    assert errors[0].provider == "lever"
    assert "503" in errors[0].message


def test_fetchers_reject_malformed_payloads() -> None:
    with httpx.Client(
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, json={"unexpected": []}))
    ) as client:
        with pytest.raises(ValueError, match="Unexpected Greenhouse payload"):
            fetch_greenhouse("incom-corp", "incom-corp", client=client)
        with pytest.raises(ValueError, match="Unexpected Lever payload"):
            fetch_lever("mon-calamari-shipyards", "mon-calamari-shipyards", client=client)
        with pytest.raises(ValueError, match="Unexpected Ashby payload"):
            fetch_ashby("bespin-energy", "bespin-energy", client=client)
