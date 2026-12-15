"""Tests for location tiering, title filtering, lead deduplication, and cache I/O."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from jobhunt.filters import (
    classify_location,
    filter_postings,
    is_known_lead,
    load_postings_cache,
    matches_title,
    save_postings_cache,
)
from jobhunt.models import Config, JobPosting, KeywordRules, Lead, LocationRules


def _sample_config() -> Config:
    return Config(
        weekly_target=3,
        stale_days=14,
        locations=LocationRules(
            preferred=["coruscant", "galactic city"],
            secondary=["naboo", "corellia"],
            exceptional=["cloud city", "bespin"],
            exclude=["tatooine", "mustafar"],
        ),
        title_keywords=KeywordRules(
            include=["engineer", "systems", "operations"],
            exclude=["padawan", "intern", "sales"],
        ),
    )


def _posting(
    posting_id: str,
    *,
    company_id: str = "incom-corp",
    title: str = "Starship Operations Engineer",
    location: str = "Coruscant",
    url: str = "https://incom.example/jobs/1",
) -> JobPosting:
    return JobPosting(
        company_id=company_id,
        posting_id=posting_id,
        title=title,
        location=location,
        url=url,
        fetched_at=datetime(2026, 12, 15, 12, 0, tzinfo=UTC),
        description="Maintain starfighter hangars.",
    )


@pytest.mark.parametrize(
    ("location", "expected"),
    [
        ("Coruscant, Core Worlds", "preferred"),
        ("Coruscant / Naboo", "preferred"),  # preferred beats secondary
        ("Theed, Naboo", "secondary"),
        ("Cloud City (Hybrid)", "exceptional"),
        ("Alderaan", "other"),
        ("Mos Eisley, Tatooine", "excluded"),
        ("Coruscant / Mustafar", "excluded"),  # exclude wins over preferred
    ],
)
def test_classify_location(location: str, expected: str) -> None:
    rules = _sample_config().locations
    assert classify_location(location, rules) == expected


def test_matches_title_include_and_exclude() -> None:
    rules = _sample_config().title_keywords
    assert matches_title("Senior Starship Operations Engineer", rules) is True
    assert matches_title("Systems Engineering Intern", rules) is False
    assert matches_title("Field Sales Representative", rules) is False
    assert matches_title("Hangar Chef", rules) is False
    # Empty include list accepts anything not excluded
    assert matches_title("Hangar Chef", KeywordRules(include=[], exclude=["intern"])) is True


def test_is_known_lead_matches_url_or_company_title() -> None:
    lead = Lead(
        id="incom-ops-1",
        company_id="incom-corp",
        title="Senior Starship Operations Engineer",
        url="https://incom.example/jobs/t65/",
        location="Coruscant",
        stage="researching",
        source="ats",
        added=date(2026, 12, 10),
    )
    by_url = _posting("p1", title="Different Title", url="https://incom.example/jobs/t65")
    by_title = _posting(
        "p2",
        title="  senior starship   operations engineer ",
        url="https://incom.example/jobs/other",
    )
    different_company = _posting(
        "p3",
        company_id="bespin-energy",
        title="Senior Starship Operations Engineer",
        url="https://bespin.example/jobs/t65",
    )

    assert is_known_lead(by_url, [lead]) is True
    assert is_known_lead(by_title, [lead]) is True
    assert is_known_lead(different_company, [lead]) is False

    # Empty URLs must not collide on unrelated titles
    empty_url_lead = lead.model_copy(update={"url": "", "title": "Other Role"})
    empty_url_posting = _posting("p4", title="Distinct Role", url="")
    assert is_known_lead(empty_url_posting, [empty_url_lead]) is False


def test_filter_postings_ranks_by_tier_and_respects_all_locations() -> None:
    cfg = _sample_config()
    existing = [
        Lead(
            id="incom-dup",
            company_id="incom-corp",
            title="Already Tracked Engineer",
            url="https://incom.example/jobs/dup",
            location="Coruscant",
            stage="applied",
            source="ats",
            added=date(2026, 12, 1),
        )
    ]
    postings = [
        _posting("1", title="Systems Engineer", location="Cloud City", url="https://x.example/1"),
        _posting("2", title="Systems Engineer", location="Coruscant", url="https://x.example/2"),
        _posting("3", title="Systems Engineer", location="Naboo", url="https://x.example/3"),
        _posting("4", title="Systems Engineer", location="Alderaan", url="https://x.example/4"),
        _posting("5", title="Systems Engineer", location="Tatooine", url="https://x.example/5"),
        _posting("6", title="Systems Intern", location="Coruscant", url="https://x.example/6"),
        _posting(
            "7",
            title="Already Tracked Engineer",
            location="Coruscant",
            url="https://incom.example/jobs/dup",
        ),
    ]

    default_results = filter_postings(postings, cfg, existing)
    assert [(fp.posting.posting_id, fp.location_tier) for fp in default_results] == [
        ("2", "preferred"),
        ("3", "secondary"),
        ("1", "exceptional"),
    ]

    all_loc_results = filter_postings(postings, cfg, existing, include_all_locations=True)
    assert [(fp.posting.posting_id, fp.location_tier) for fp in all_loc_results] == [
        ("2", "preferred"),
        ("3", "secondary"),
        ("1", "exceptional"),
        ("4", "other"),
    ]


def test_postings_cache_round_trip(tmp_path: Path) -> None:
    cache_path = tmp_path / "cache" / "postings.json"
    assert load_postings_cache(cache_path) == []

    postings = [
        _posting("p1", title="Fleet Operations Engineer", location="Coruscant"),
        _posting("p2", title="Droid Systems Engineer", location="Naboo", url="https://x.example/2"),
    ]
    save_postings_cache(cache_path, postings)
    loaded = load_postings_cache(cache_path)
    assert loaded == postings
