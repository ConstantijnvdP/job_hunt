"""Public ATS job-board fetchers for Greenhouse, Lever, and Ashby."""

from __future__ import annotations

import html as html_lib
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from bs4 import BeautifulSoup
from markdownify import markdownify

from jobhunt.models import AtsProvider, Company, JobPosting

DEFAULT_TIMEOUT_SECONDS = 20.0
_BLANK_LINES_RE = re.compile(r"\n{3,}")


@dataclass(frozen=True)
class FetchError:
    """Isolated failure captured while polling a single company's ATS board."""

    company_id: str
    provider: AtsProvider
    board: str
    message: str


@contextmanager
def _managed_client(
    client: httpx.Client | None,
    timeout: float,
) -> Iterator[httpx.Client]:
    """Yield an injected `httpx.Client` or open and close a temporary one."""
    if client is not None:
        yield client
        return
    with httpx.Client(timeout=timeout, follow_redirects=True) as managed:
        yield managed


def _parse_iso_datetime(value: Any) -> datetime | None:
    """Parse an ISO 8601 timestamp string into a timezone-aware datetime."""
    if not isinstance(value, str) or not value.strip():
        return None
    dt = datetime.fromisoformat(value.strip())
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _parse_epoch_millis(value: Any) -> datetime | None:
    """Parse a Unix timestamp in milliseconds into a UTC datetime."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return datetime.fromtimestamp(value / 1000.0, tz=UTC)


def html_to_markdown(html: str) -> str:
    """Convert raw ATS HTML descriptions into clean Markdown text."""
    if not html or not html.strip():
        return ""
    raw = html_lib.unescape(html) if ("<" not in html and "&lt;" in html) else html
    soup = BeautifulSoup(raw, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    rendered = markdownify(str(soup), heading_style="ATX", bullets="-")
    lines = [line.rstrip() for line in rendered.splitlines()]
    collapsed = _BLANK_LINES_RE.sub("\n\n", "\n".join(lines))
    return collapsed.strip()


def fetch_greenhouse(
    company_id: str,
    board: str,
    *,
    client: httpx.Client | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> list[JobPosting]:
    """Fetch and normalize open postings from a public Greenhouse board."""
    url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs"
    with _managed_client(client, timeout) as http:
        response = http.get(url, params={"content": "true"}, timeout=timeout)
        response.raise_for_status()
        payload = response.json()

    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise ValueError(f"Unexpected Greenhouse payload for board '{board}'")

    fetched_at = datetime.now(UTC)
    postings: list[JobPosting] = []
    for item in payload["jobs"]:
        loc_obj = item.get("location")
        location = loc_obj.get("name", "") if isinstance(loc_obj, dict) else ""
        departments = [
            d["name"]
            for d in item.get("departments", [])
            if isinstance(d, dict) and d.get("name")
        ]
        postings.append(
            JobPosting(
                company_id=company_id,
                posting_id=str(item["id"]),
                title=str(item["title"]).strip(),
                location=str(location).strip(),
                url=str(item["absolute_url"]).strip(),
                department=", ".join(departments),
                updated_at=_parse_iso_datetime(item.get("updated_at")),
                fetched_at=fetched_at,
                description=html_to_markdown(str(item.get("content") or "")),
            )
        )
    return postings


def fetch_lever(
    company_id: str,
    board: str,
    *,
    client: httpx.Client | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> list[JobPosting]:
    """Fetch and normalize open postings from a public Lever board."""
    url = f"https://api.lever.co/v0/postings/{board}"
    with _managed_client(client, timeout) as http:
        response = http.get(url, params={"mode": "json"}, timeout=timeout)
        response.raise_for_status()
        payload = response.json()

    if not isinstance(payload, list):
        raise ValueError(f"Unexpected Lever payload for board '{board}'")

    fetched_at = datetime.now(UTC)
    postings: list[JobPosting] = []
    for item in payload:
        categories = item.get("categories") if isinstance(item.get("categories"), dict) else {}
        location = str(categories.get("location") or "").strip()
        department = str(categories.get("department") or categories.get("team") or "").strip()
        posting_url = str(item.get("hostedUrl") or item.get("applyUrl") or "").strip()

        parts: list[str] = []
        intro = str(item.get("descriptionPlain") or "").strip()
        if not intro and item.get("description"):
            intro = html_to_markdown(str(item["description"]))
        if intro:
            parts.append(intro)

        for section in item.get("lists") or []:
            if not isinstance(section, dict):
                continue
            heading = str(section.get("text") or "").strip()
            body = html_to_markdown(str(section.get("content") or ""))
            if heading and body:
                parts.append(f"## {heading}\n\n{body}")
            elif body:
                parts.append(body)

        additional = str(item.get("additionalPlain") or "").strip()
        if not additional and item.get("additional"):
            additional = html_to_markdown(str(item["additional"]))
        if additional:
            parts.append(additional)

        postings.append(
            JobPosting(
                company_id=company_id,
                posting_id=str(item["id"]),
                title=str(item["text"]).strip(),
                location=location,
                url=posting_url,
                department=department,
                updated_at=_parse_epoch_millis(item.get("createdAt")),
                fetched_at=fetched_at,
                description="\n\n".join(parts),
            )
        )
    return postings


def fetch_ashby(
    company_id: str,
    board: str,
    *,
    client: httpx.Client | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> list[JobPosting]:
    """Fetch and normalize open postings from a public Ashby job board."""
    url = f"https://api.ashbyhq.com/posting-api/job-board/{board}"
    with _managed_client(client, timeout) as http:
        response = http.get(url, timeout=timeout)
        response.raise_for_status()
        payload = response.json()

    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise ValueError(f"Unexpected Ashby payload for board '{board}'")

    fetched_at = datetime.now(UTC)
    postings: list[JobPosting] = []
    for item in payload["jobs"]:
        posting_url = str(item.get("jobUrl") or item.get("applyUrl") or "").strip()
        posting_id = str(item.get("id") or posting_url)
        location = str(item.get("location") or item.get("locationName") or "").strip()
        department = str(item.get("department") or item.get("team") or "").strip()

        description = str(item.get("descriptionPlain") or "").strip()
        if not description:
            raw_html = str(item.get("descriptionHtml") or item.get("description") or "")
            description = html_to_markdown(raw_html)

        updated_at = _parse_iso_datetime(item.get("updatedAt") or item.get("publishedAt"))
        postings.append(
            JobPosting(
                company_id=company_id,
                posting_id=posting_id,
                title=str(item["title"]).strip(),
                location=location,
                url=posting_url,
                department=department,
                updated_at=updated_at,
                fetched_at=fetched_at,
                description=description,
            )
        )
    return postings


def fetch_company_board(
    company: Company,
    *,
    client: httpx.Client | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> list[JobPosting]:
    """Dispatch a single company with configured ATS metadata to its fetcher."""
    if company.ats is None:
        return []
    provider = company.ats.provider
    board = company.ats.board
    if provider == "greenhouse":
        return fetch_greenhouse(company.id, board, client=client, timeout=timeout)
    if provider == "lever":
        return fetch_lever(company.id, board, client=client, timeout=timeout)
    if provider == "ashby":
        return fetch_ashby(company.id, board, client=client, timeout=timeout)
    raise ValueError(f"Unsupported ATS provider: {provider}")


def fetch_all_boards(
    companies: list[Company],
    *,
    client: httpx.Client | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> tuple[list[JobPosting], list[FetchError]]:
    """Poll all configured ATS boards with isolated per-company error handling."""
    postings: list[JobPosting] = []
    errors: list[FetchError] = []

    with _managed_client(client, timeout) as http:
        for company in companies:
            if company.ats is None:
                continue
            try:
                postings.extend(fetch_company_board(company, client=http, timeout=timeout))
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                errors.append(
                    FetchError(
                        company_id=company.id,
                        provider=company.ats.provider,
                        board=company.ats.board,
                        message=str(exc),
                    )
                )

    return postings, errors
