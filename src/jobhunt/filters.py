"""Deterministic location tiering, title filtering, lead deduplication, and caching."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import TypeAdapter

from jobhunt.models import Config, JobPosting, KeywordRules, Lead, LocationRules

LocationTier = Literal["preferred", "secondary", "exceptional", "other", "excluded"]
LOCATION_TIER_ORDER: tuple[LocationTier, ...] = (
    "preferred",
    "secondary",
    "exceptional",
    "other",
    "excluded",
)
_TIER_RANK: dict[LocationTier, int] = {tier: idx for idx, tier in enumerate(LOCATION_TIER_ORDER)}
_POSTINGS_ADAPTER: TypeAdapter[list[JobPosting]] = TypeAdapter(list[JobPosting])


@dataclass(frozen=True)
class FilteredPosting:
    """A matched, unlogged posting paired with its classified location tier."""

    posting: JobPosting
    location_tier: LocationTier


def _contains_any(text_lower: str, keywords: list[str]) -> bool:
    """Return True if any non-empty keyword appears in `text_lower`."""
    return any(kw.strip().lower() in text_lower for kw in keywords if kw.strip())


def _normalize_url(url: str) -> str:
    """Normalize a URL for deduplication comparisons."""
    return url.strip().rstrip("/").lower()


def _normalize_title(title: str) -> str:
    """Normalize whitespace and casing for title deduplication."""
    return " ".join(title.lower().split())


def classify_location(location: str, rules: LocationRules) -> LocationTier:
    """Classify a posting location string against configured tiers and exclusions."""
    loc_lower = location.lower()
    if _contains_any(loc_lower, rules.exclude):
        return "excluded"
    if _contains_any(loc_lower, rules.preferred):
        return "preferred"
    if _contains_any(loc_lower, rules.secondary):
        return "secondary"
    if _contains_any(loc_lower, rules.exceptional):
        return "exceptional"
    return "other"


def matches_title(title: str, rules: KeywordRules) -> bool:
    """Return True if `title` passes include and exclude keyword rules."""
    title_lower = title.lower()
    if _contains_any(title_lower, rules.exclude):
        return False
    active_includes = [kw for kw in rules.include if kw.strip()]
    if not active_includes:
        return True
    return _contains_any(title_lower, active_includes)


def is_known_lead(posting: JobPosting, leads: list[Lead]) -> bool:
    """Return True if `posting` duplicates an existing lead by URL or `(company_id, title)`."""
    posting_url = _normalize_url(posting.url)
    posting_title = _normalize_title(posting.title)

    for lead in leads:
        lead_url = _normalize_url(lead.url)
        if posting_url and lead_url and posting_url == lead_url:
            return True
        if posting.company_id == lead.company_id and posting_title == _normalize_title(lead.title):
            return True
    return False


def filter_postings(
    postings: list[JobPosting],
    config: Config,
    leads: list[Lead],
    *,
    include_all_locations: bool = False,
) -> list[FilteredPosting]:
    """Filter, deduplicate, and rank postings by configured location tier."""
    matched: list[FilteredPosting] = []
    for posting in postings:
        if is_known_lead(posting, leads):
            continue
        if not matches_title(posting.title, config.title_keywords):
            continue
        tier = classify_location(posting.location, config.locations)
        if tier == "excluded":
            continue
        if tier == "other" and not include_all_locations:
            continue
        matched.append(FilteredPosting(posting=posting, location_tier=tier))

    matched.sort(
        key=lambda fp: (
            _TIER_RANK[fp.location_tier],
            fp.posting.company_id,
            fp.posting.title.lower(),
        )
    )
    return matched


def save_postings_cache(cache_path: Path, postings: list[JobPosting]) -> None:
    """Serialize normalized postings to `cache_path` (JSON) atomically."""
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    payload = _POSTINGS_ADAPTER.dump_json(postings, indent=2).decode("utf-8") + "\n"

    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=cache_path.parent,
            prefix=".postings-",
            suffix=".json.tmp",
            delete=False,
        ) as tmp_file:
            tmp_path = Path(tmp_file.name)
            tmp_file.write(payload)
        os.replace(tmp_path, cache_path)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink()
        raise


def load_postings_cache(cache_path: Path) -> list[JobPosting]:
    """Load cached `JobPosting` entries from `cache_path`."""
    if not cache_path.is_file():
        return []
    return _POSTINGS_ADAPTER.validate_json(cache_path.read_bytes())
