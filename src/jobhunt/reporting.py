"""Weekly outreach cadence, active pipeline grouping, and staleness nudges."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from jobhunt.models import Company, DataStore, Interaction, InteractionKind, Lead, LeadStage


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
    """Bucket interactions by ISO week (Monday to Sunday) for the last `weeks` weeks.

    Returns one `WeeklyCadence` per ISO week up to and including the week of
    `as_of` (defaults to `date.today()`), ordered chronologically.
    """
    raise NotImplementedError


def find_stale_leads(
    leads: list[Lead],
    interactions: list[Interaction],
    stale_days: int,
    *,
    as_of: date | None = None,
) -> list[StaleLead]:
    """Find active leads missing `next_action` or untouched for more than `stale_days`.

    Active stages are `new`, `researching`, `applied`, `interviewing`, and `offer`.
    A lead's `last_activity` is `max(lead.added, latest interaction date for that lead)`.
    """
    raise NotImplementedError


def find_untouched_high_priority(
    companies: list[Company],
    leads: list[Lead],
    interactions: list[Interaction],
) -> list[Company]:
    """Return `high`-priority companies with zero tracked leads and zero interactions."""
    raise NotImplementedError


def build_status_report(
    store: DataStore,
    *,
    weeks: int = 4,
    as_of: date | None = None,
) -> StatusReport:
    """Assemble the complete `StatusReport` for a validated `DataStore`."""
    raise NotImplementedError
