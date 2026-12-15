"""Public ATS job-board fetchers for Greenhouse, Lever, and Ashby."""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from jobhunt.models import AtsProvider, Company, JobPosting

DEFAULT_TIMEOUT_SECONDS: float = 20.0


@dataclass(frozen=True)
class FetchError:
    """Isolated failure captured while polling a single company's ATS board."""

    company_id: str
    provider: AtsProvider
    board: str
    message: str


def html_to_markdown(html: str) -> str:
    """Convert raw ATS HTML descriptions into clean Markdown text.

    Unescapes HTML entities as needed, parses with `beautifulsoup4` using the
    stdlib `html.parser` backend, and renders readable Markdown via `markdownify`
    so headings and bullet lists remain intact.
    """
    raise NotImplementedError


def fetch_greenhouse(
    company_id: str,
    board: str,
    *,
    client: httpx.Client | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> list[JobPosting]:
    """Fetch and normalize open postings from a public Greenhouse board.

    Queries `https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true`
    and converts HTML `content` via `html_to_markdown`.
    """
    raise NotImplementedError


def fetch_lever(
    company_id: str,
    board: str,
    *,
    client: httpx.Client | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> list[JobPosting]:
    """Fetch and normalize open postings from a public Lever board.

    Queries `https://api.lever.co/v0/postings/{board}?mode=json` and combines
    `descriptionPlain` with structured `lists` sections.
    """
    raise NotImplementedError


def fetch_ashby(
    company_id: str,
    board: str,
    *,
    client: httpx.Client | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> list[JobPosting]:
    """Fetch and normalize open postings from a public Ashby job board.

    Queries `https://api.ashbyhq.com/posting-api/job-board/{board}` and uses
    `descriptionPlain`, falling back to `html_to_markdown` on HTML content.
    """
    raise NotImplementedError


def fetch_company_board(
    company: Company,
    *,
    client: httpx.Client | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> list[JobPosting]:
    """Dispatch a single company with configured ATS metadata to its fetcher.

    Returns an empty list if `company.ats` is `None`.
    """
    raise NotImplementedError


def fetch_all_boards(
    companies: list[Company],
    *,
    client: httpx.Client | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> tuple[list[JobPosting], list[FetchError]]:
    """Poll all configured ATS boards with isolated per-company error handling.

    Failures on one board are recorded as `FetchError` entries rather than
    aborting the remaining companies.
    """
    raise NotImplementedError
