"""Tests for ISO-week cadence, stale-lead detection, and untouched priority companies."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from jobhunt.models import Interaction, Lead, load_datastore
from jobhunt.reporting import (
    build_status_report,
    compute_weekly_cadence,
    find_stale_leads,
    find_untouched_high_priority,
)


def test_compute_weekly_cadence_buckets_iso_weeks_across_year_boundary() -> None:
    interactions = [
        Interaction(date=date(2026, 12, 28), kind="outreach", summary="Monday of ISO W53."),
        Interaction(date=date(2027, 1, 3), kind="coffee-chat", summary="Sunday of ISO W53."),
        Interaction(date=date(2027, 1, 4), kind="interview", summary="Monday of ISO W01."),
    ]
    weeks = compute_weekly_cadence(interactions, weekly_target=3, weeks=2, as_of=date(2027, 1, 6))

    assert len(weeks) == 2
    assert (weeks[0].iso_year, weeks[0].iso_week) == (2026, 53)
    assert weeks[0].week_start == date(2026, 12, 28)
    assert weeks[0].total == 2
    assert weeks[0].by_kind == {"coffee-chat": 1, "outreach": 1}

    assert (weeks[1].iso_year, weeks[1].iso_week) == (2027, 1)
    assert weeks[1].week_start == date(2027, 1, 4)
    assert weeks[1].total == 1
    assert weeks[1].by_kind == {"interview": 1}


def test_compute_weekly_cadence_rejects_non_positive_weeks() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        compute_weekly_cadence([], weekly_target=3, weeks=0)


def test_find_stale_leads_uses_latest_interaction_and_skips_closed_stages() -> None:
    leads = [
        Lead(
            id="fresh-via-interaction",
            company_id="incom-corp",
            title="Ops Engineer",
            url="https://incom.example/1",
            location="Coruscant",
            stage="interviewing",
            source="ats",
            added=date(2026, 11, 1),
            next_action="Prep panel.",
        ),
        Lead(
            id="missing-action",
            company_id="incom-corp",
            title="Systems Engineer",
            url="https://incom.example/2",
            location="Coruscant",
            stage="researching",
            source="ats",
            added=date(2026, 12, 14),
            next_action="   ",
        ),
        Lead(
            id="truly-stale",
            company_id="incom-corp",
            title="Fleet Engineer",
            url="https://incom.example/3",
            location="Coruscant",
            stage="applied",
            source="direct",
            added=date(2026, 11, 10),
            next_action="Send follow-up.",
        ),
        Lead(
            id="closed-passed",
            company_id="incom-corp",
            title="Closed Role",
            url="https://incom.example/4",
            location="Coruscant",
            stage="passed",
            source="board",
            added=date(2026, 10, 1),
            next_action="",
        ),
    ]
    interactions = [
        Interaction(
            date=date(2026, 12, 12),
            kind="call",
            company_id="incom-corp",
            lead_id="fresh-via-interaction",
            summary="Recent hiring manager call.",
        )
    ]

    stale = find_stale_leads(leads, interactions, stale_days=14, as_of=date(2026, 12, 15))
    assert [(item.lead.id, item.days_stale, item.missing_next_action) for item in stale] == [
        ("truly-stale", 35, False),
        ("missing-action", 1, True),
    ]


def test_build_status_report_on_examples_dataset(examples_dir: Path) -> None:
    store = load_datastore(examples_dir)
    report = build_status_report(store, weeks=4, as_of=date(2026, 12, 15))

    assert len(report.weeks) == 4
    # ISO W50 (2026-12-07..13) has 3 interactions; W51 (2026-12-14..20) has 1
    assert report.weeks[-2].total == 3
    assert report.weeks[-1].total == 1

    # Active leads exclude the passed Kuat lead
    assert list(report.active_leads_by_stage.keys()) == ["researching", "applied", "interviewing"]
    assert [item.lead.id for item in report.stale_leads] == ["incom-logistics-2026"]
    assert report.stale_leads[0].missing_next_action is True
    assert report.stale_leads[0].days_stale == 27

    assert [company.id for company in report.untouched_high_priority] == ["bespin-energy"]


def test_find_untouched_high_priority_counts_interactions_without_leads(examples_dir: Path) -> None:
    store = load_datastore(examples_dir)
    outreach_only = Interaction(
        date=date(2026, 12, 15),
        kind="outreach",
        company_id="bespin-energy",
        summary="Intro outreach before any role opened.",
    )
    untouched = find_untouched_high_priority(
        store.companies,
        store.leads,
        [*store.interactions, outreach_only],
    )
    assert untouched == []
