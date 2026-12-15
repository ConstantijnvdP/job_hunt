"""Pydantic data models, cross-file validation, and YAML I/O helpers."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, ValidationInfo, model_validator

CompanySize = Literal["<50", "50-200", "200-1000", "1000+"]
WorkMode = Literal["in-person", "hybrid", "remote", "unknown"]
Priority = Literal["high", "medium", "watch"]
AtsProvider = Literal["greenhouse", "lever", "ashby"]
LeadStage = Literal[
    "new",
    "researching",
    "applied",
    "interviewing",
    "offer",
    "passed",
    "rejected",
    "withdrawn",
]
LeadSource = Literal["ats", "referral", "direct", "outreach", "board"]
InteractionKind = Literal[
    "submission",
    "call",
    "coffee-chat",
    "interview",
    "outreach",
    "follow-up",
]

ACTIVE_LEAD_STAGES: frozenset[LeadStage] = frozenset(
    {"new", "researching", "applied", "interviewing", "offer"}
)
DEFAULT_DATA_DIR = Path("user_data")
DATA_DIR_ENV_VAR = "JOBHUNT_DATA_DIR"

HostResolver = Callable[[str], list[str]]


class _StrictModel(BaseModel):
    """Base model rejecting unknown keys so typos in hand-edited YAML fail fast."""

    model_config = ConfigDict(extra="forbid")


class LocationRules(_StrictModel):
    """Location tier keywords and exclusions from config.yaml."""

    preferred: list[str] = Field(default_factory=list)
    secondary: list[str] = Field(default_factory=list)
    exceptional: list[str] = Field(default_factory=list)
    exclude: list[str] = Field(default_factory=list)


class KeywordRules(_StrictModel):
    """Case-insensitive title include and exclude keyword rules."""

    include: list[str] = Field(default_factory=list)
    exclude: list[str] = Field(default_factory=list)


class LlmConfig(_StrictModel):
    """Optional OpenAI-compatible LLM endpoint configuration (Phase 2)."""

    base_url: str
    model: str
    timeout_seconds: PositiveInt = 180
    allow_remote: bool = False
    api_key_env: str = ""


class Config(_StrictModel):
    """User search targets, filtering rules, and optional LLM settings."""

    weekly_target: PositiveInt
    stale_days: PositiveInt
    locations: LocationRules = Field(default_factory=LocationRules)
    title_keywords: KeywordRules = Field(default_factory=KeywordRules)
    llm: LlmConfig | None = None


class AtsConfig(_StrictModel):
    """Public ATS board identifier for a watchlisted company."""

    provider: AtsProvider
    board: str


class Company(_StrictModel):
    """Watchlisted company entry from companies.yaml."""

    id: str
    name: str
    sector: str
    size: CompanySize
    locations: list[str] = Field(default_factory=list)
    work_mode: WorkMode = "unknown"
    priority: Priority
    careers_url: str
    ats: AtsConfig | None = None
    why: str = ""
    flags: str = ""
    contacts: list[str] = Field(default_factory=list)


class Lead(_StrictModel):
    """Tracked role in the job-search pipeline from leads.yaml."""

    id: str
    company_id: str
    title: str
    url: str
    location: str
    work_mode: WorkMode = "unknown"
    stage: LeadStage
    resume: str = "general"
    source: LeadSource
    added: date
    fit_summary: str = ""
    next_action: str = ""


class Interaction(_StrictModel):
    """Single outreach, application, or interview event from interactions.yaml."""

    date: date
    kind: InteractionKind
    company_id: str | None = None
    lead_id: str | None = None
    person: str | None = None
    summary: str
    rubric_signal: str | None = None


class JobPosting(_StrictModel):
    """Normalized ATS posting cached to cache/postings.json."""

    company_id: str
    posting_id: str
    title: str
    location: str
    url: str
    department: str = ""
    updated_at: datetime | None = None
    fetched_at: datetime
    description: str = ""


class TriageResult(_StrictModel):
    """Structured LLM triage output for a cached job posting (Phase 2)."""

    company_id: str
    posting_id: str
    summary: str
    green_flags: list[str] = Field(default_factory=list)
    red_flags: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    interview_questions: list[str] = Field(default_factory=list)


class DataStore(_StrictModel):
    """Validated view across all YAML files in a data directory."""

    config: Config
    companies: list[Company]
    leads: list[Lead]
    interactions: list[Interaction]

    @model_validator(mode="after")
    def _validate_references(self, info: ValidationInfo) -> DataStore:
        """Verify unique IDs, valid foreign keys, and LLM host policy.

        Checks:
        - `companies` have unique `id` values.
        - `leads` have unique `id` values and reference an existing `company_id`.
        - `interactions` reference existing `company_id` and `lead_id` when set,
          and when both are set, `interaction.company_id` matches `lead.company_id`.
        - `config.llm`, when present, passes `validate_llm_host` (honoring an
          optional `resolver` passed in Pydantic validation `context`).
        """
        raise NotImplementedError


def validate_llm_host(
    llm: LlmConfig,
    *,
    resolver: HostResolver | None = None,
) -> None:
    """Enforce loopback or private-LAN host policy unless `allow_remote` is True.

    Parses `llm.base_url`, verifies an `http`/`https` scheme and non-empty host,
    and when `llm.allow_remote` is False requires every resolved IP address to be
    loopback (`127.0.0.0/8`, `::1`) or private RFC 1918 / ULA. Accepts an optional
    `resolver` mapping a hostname to IP strings for offline testing.

    Raises:
        ValueError: If `base_url` is malformed or resolves outside private networks
            while `allow_remote` is False.
    """
    raise NotImplementedError


def resolve_data_dir(data_dir: Path | None = None) -> Path:
    """Resolve the active data directory from CLI flag, env var, or default.

    Precedence: explicit `data_dir` > `$JOBHUNT_DATA_DIR` > `./user_data`.
    """
    raise NotImplementedError


def load_datastore(
    data_dir: Path,
    *,
    resolver: HostResolver | None = None,
) -> DataStore:
    """Load and validate config, companies, leads, and interactions from YAML files.

    Reads `config.yaml`, `companies.yaml`, `leads.yaml`, and `interactions.yaml`
    under `data_dir` using `ruamel.yaml` and returns a validated `DataStore`.
    """
    raise NotImplementedError


def append_interaction(data_dir: Path, interaction: Interaction) -> None:
    """Append a validated interaction to `interactions.yaml`, preserving comments.

    Uses `ruamel.yaml` round-trip mode, omits fields whose value is `None`, and
    writes atomically via a temporary file in `data_dir`.
    """
    raise NotImplementedError
