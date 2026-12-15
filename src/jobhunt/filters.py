"""Deterministic location tiering, title filtering, lead deduplication, and caching."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from jobhunt.models import Config, JobPosting, KeywordRules, Lead, LocationRules

LocationTier = Literal["preferred", "secondary", "exceptional", "other", "excluded"]
LOCATION_TIER_ORDER: tuple[LocationTier, ...] = (
    "preferred",
    "secondary",
    "exceptional",
    "other",
    "excluded",
)


@dataclass(frozen=True)
class FilteredPosting:
    """A matched, unlogged posting paired with its classified location tier."""

    posting: JobPosting
    location_tier: LocationTier


def classify_location(location: str, rules: LocationRules) -> LocationTier:
    """Classify a posting location string against configured tiers and exclusions.

    Matching is case-insensitive substring matching. Exclusions take precedence,
    followed by `preferred`, `secondary`, and `exceptional`; unmatched strings
    return `"other"`.
    """
    raise NotImplementedError


def matches_title(title: str, rules: KeywordRules) -> bool:
    """Return True if `title` passes include and exclude keyword rules.

    Matching is case-insensitive. Exclude keywords always reject the title.
    If `rules.include` is non-empty, at least one include keyword must match.
    """
    raise NotImplementedError


def is_known_lead(posting: JobPosting, leads: list[Lead]) -> bool:
    """Return True if `posting` duplicates an existing lead by URL or `(company_id, title)`.

    URL comparison normalizes surrounding whitespace and trailing slashes; title
    comparison is case-insensitive and whitespace-normalized.
    """
    raise NotImplementedError


def filter_postings(
    postings: list[JobPosting],
    config: Config,
    leads: list[Lead],
    *,
    include_all_locations: bool = False,
) -> list[FilteredPosting]:
    """Filter, deduplicate, and rank postings by configured location tier.

    Drops postings matching `leads` or failing `matches_title`. Drops `"excluded"`
    locations always, and drops `"other"` locations unless `include_all_locations`
    is True. Results are sorted by tier priority, then company ID and title.
    """
    raise NotImplementedError


def save_postings_cache(cache_path: Path, postings: list[JobPosting]) -> None:
    """Serialize normalized postings to `cache_path` (JSON) atomically."""
    raise NotImplementedError


def load_postings_cache(cache_path: Path) -> list[JobPosting]:
    """Load cached `JobPosting` entries from `cache_path`."""
    raise NotImplementedError
