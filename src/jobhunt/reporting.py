"""Weekly outreach cadence, active pipeline grouping, and staleness nudges."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from jobhunt.models import (
    ACTIVE_LEAD_STAGES,
    Company,
    DataStore,
    Interaction,
    InteractionKind,
    Lead,
    LeadStage,
)

ACTIVE_STAGE_ORDER: tuple[LeadStage, ...] = (
    "new",
    "researching",
    "applied",
    "interviewing",
    "offer",
)


@dataclass(frozen=True)
class WeeklyCadence:
    """Interaction counts for a single ISO week (Monday through Sunday)."""

    iso_year: int
    iso_week: int
    week_start: date
    total: int
    target: int
    by_kind: dict[InteractionKind, int]


@dataclass(frozen=True)
class StaleLead:
    """Active lead flagged for missing `next_action` or exceeding `stale_days`."""

    lead: Lead
    last_activity: date
    days_stale: int
    missing_next_action: bool


@dataclass(frozen=True)
class StatusReport:
    """Structured pipeline and cadence summary rendered by `jobhunt status`."""

    as_of: date
    weeks: list[WeeklyCadence]
    active_leads_by_stage: dict[LeadStage, list[Lead]]
    stale_leads: list[StaleLead]
    untouched_high_priority: list[Company]


def compute_weekly_cadence(
    interactions: list[Interaction],
    weekly_target: int,
    *,
    weeks: int = 4,
    as_of: date | None = None,
) -> list[WeeklyCadence]:
    """Bucket interactions by ISO week (Monday to Sunday) for the last `weeks` weeks."""
    if weeks < 1:
        raise ValueError("weeks must be at least 1")

    today = as_of if as_of is not None else date.today()
    current_monday = today - timedelta(days=today.weekday())

    buckets: dict[tuple[int, int], Counter[InteractionKind]] = defaultdict(Counter)
    for interaction in interactions:
        iso_year, iso_week, _ = interaction.date.isocalendar()
        buckets[(iso_year, iso_week)][interaction.kind] += 1

    cadence: list[WeeklyCadence] = []
    for offset in range(weeks - 1, -1, -1):
        week_start = current_monday - timedelta(weeks=offset)
        iso_year, iso_week, _ = week_start.isocalendar()
        counts = buckets.get((iso_year, iso_week), Counter())
        by_kind: dict[InteractionKind, int] = dict(sorted(counts.items()))
        cadence.append(
            WeeklyCadence(
                iso_year=iso_year,
                iso_week=iso_week,
                week_start=week_start,
                total=sum(by_kind.values()),
                target=weekly_target,
                by_kind=by_kind,
            )
        )
    return cadence


def find_stale_leads(
    leads: list[Lead],
    interactions: list[Interaction],
    stale_days: int,
    *,
    as_of: date | None = None,
) -> list[StaleLead]:
    """Find active leads missing `next_action` or untouched for more than `stale_days`."""
    today = as_of if as_of is not None else date.today()

    latest_by_lead: dict[str, date] = {}
    for interaction in interactions:
        if interaction.lead_id is None:
            continue
        prev = latest_by_lead.get(interaction.lead_id)
        if prev is None or interaction.date > prev:
            latest_by_lead[interaction.lead_id] = interaction.date

    flagged: list[StaleLead] = []
    for lead in leads:
        if lead.stage not in ACTIVE_LEAD_STAGES:
            continue
        last_activity = max(lead.added, latest_by_lead.get(lead.id, lead.added))
        days_stale = max(0, (today - last_activity).days)
        missing_next_action = not lead.next_action.strip()
        if missing_next_action or days_stale > stale_days:
            flagged.append(
                StaleLead(
                    lead=lead,
                    last_activity=last_activity,
                    days_stale=days_stale,
                    missing_next_action=missing_next_action,
                )
            )

    flagged.sort(key=lambda item: (-item.days_stale, item.lead.company_id, item.lead.id))
    return flagged


def find_untouched_high_priority(
    companies: list[Company],
    leads: list[Lead],
    interactions: list[Interaction],
) -> list[Company]:
    """Return `high`-priority companies with zero tracked leads and zero interactions."""
    touched: set[str] = {lead.company_id for lead in leads}
    touched.update(
        interaction.company_id
        for interaction in interactions
        if interaction.company_id is not None
    )
    untouched = [
        company
        for company in companies
        if company.priority == "high" and company.id not in touched
    ]
    untouched.sort(key=lambda company: company.id)
    return untouched


def build_status_report(
    store: DataStore,
    *,
    weeks: int = 4,
    as_of: date | None = None,
) -> StatusReport:
    """Assemble the complete `StatusReport` for a validated `DataStore`."""
    today = as_of if as_of is not None else date.today()

    by_stage_map: dict[LeadStage, list[Lead]] = defaultdict(list)
    for lead in store.leads:
        if lead.stage in ACTIVE_LEAD_STAGES:
            by_stage_map[lead.stage].append(lead)

    active_leads_by_stage: dict[LeadStage, list[Lead]] = {
        stage: sorted(by_stage_map[stage], key=lambda item: (item.company_id, item.id))
        for stage in ACTIVE_STAGE_ORDER
        if stage in by_stage_map
    }

    return StatusReport(
        as_of=today,
        weeks=compute_weekly_cadence(
            store.interactions,
            store.config.weekly_target,
            weeks=weeks,
            as_of=today,
        ),
        active_leads_by_stage=active_leads_by_stage,
        stale_leads=find_stale_leads(
            store.leads,
            store.interactions,
            store.config.stale_days,
            as_of=today,
        ),
        untouched_high_priority=find_untouched_high_priority(
            store.companies,
            store.leads,
            store.interactions,
        ),
    )
