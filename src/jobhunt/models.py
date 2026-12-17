"""Pydantic data models, cross-file validation, and YAML I/O helpers."""

from __future__ import annotations

import ipaddress
import os
import socket
import tempfile
from collections import Counter
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlparse

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PositiveInt,
    ValidationInfo,
    model_validator,
)
from ruamel.yaml import YAML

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


def _coerce_work_modes(value: Any) -> Any:
    """Wrap a single work-mode string in a one-element list before item validation."""
    if isinstance(value, str):
        return [value]
    return value


def _validate_work_modes(modes: list[WorkMode]) -> list[WorkMode]:
    """Ensure work_mode is non-empty, has no duplicates, and does not mix 'unknown'."""
    if not modes:
        raise ValueError("work_mode must contain at least one value")
    if len(set(modes)) != len(modes):
        raise ValueError(f"Duplicate entries in work_mode: {modes}")
    if "unknown" in modes and len(modes) > 1:
        raise ValueError("work_mode cannot combine 'unknown' with other modes")
    return modes


def _default_work_modes() -> list[WorkMode]:
    """Return the default one-element work_mode list."""
    return ["unknown"]


WorkModes = Annotated[
    list[WorkMode],
    BeforeValidator(_coerce_work_modes),
    AfterValidator(_validate_work_modes),
]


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
    work_mode: WorkModes = Field(default_factory=_default_work_modes)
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
    work_mode: WorkModes = Field(default_factory=_default_work_modes)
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
        """Verify unique IDs, valid foreign keys, and LLM host policy."""
        errors: list[str] = []

        dup_companies = sorted(
            cid for cid, count in Counter(c.id for c in self.companies).items() if count > 1
        )
        if dup_companies:
            errors.append(f"Duplicate company IDs: {', '.join(dup_companies)}")

        dup_leads = sorted(
            lid for lid, count in Counter(lead.id for lead in self.leads).items() if count > 1
        )
        if dup_leads:
            errors.append(f"Duplicate lead IDs: {', '.join(dup_leads)}")

        company_ids = {c.id for c in self.companies}
        lead_by_id = {lead.id: lead for lead in self.leads}

        for lead in self.leads:
            if lead.company_id not in company_ids:
                errors.append(f"Lead '{lead.id}' references unknown company_id '{lead.company_id}'")

        for idx, interaction in enumerate(self.interactions):
            if interaction.company_id is not None and interaction.company_id not in company_ids:
                errors.append(
                    f"Interaction #{idx} references unknown company_id '{interaction.company_id}'"
                )
            if interaction.lead_id is not None:
                linked_lead = lead_by_id.get(interaction.lead_id)
                if linked_lead is None:
                    errors.append(
                        f"Interaction #{idx} references unknown lead_id '{interaction.lead_id}'"
                    )
                elif (
                    interaction.company_id is not None
                    and linked_lead.company_id != interaction.company_id
                ):
                    errors.append(
                        f"Interaction #{idx} has company_id '{interaction.company_id}' "
                        f"but lead '{interaction.lead_id}' belongs to '{linked_lead.company_id}'"
                    )

        if self.config.llm is not None:
            resolver: HostResolver | None = None
            if isinstance(info.context, dict):
                resolver = info.context.get("resolver")
            try:
                validate_llm_host(self.config.llm, resolver=resolver)
            except ValueError as exc:
                errors.append(str(exc))

        if errors:
            raise ValueError("; ".join(errors))
        return self


def _is_private_or_loopback(ip_str: str) -> bool:
    """Return True only for loopback, RFC 1918 IPv4, or IPv6 ULA addresses."""
    addr = ipaddress.ip_address(ip_str)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    if addr.is_loopback:
        return True
    return bool(
        addr.is_private
        and not addr.is_link_local
        and not addr.is_unspecified
        and not addr.is_multicast
    )


def _default_resolve_host(hostname: str) -> list[str]:
    """Resolve `hostname` to unique IP strings via `socket.getaddrinfo`."""
    try:
        infos = socket.getaddrinfo(hostname, None)
    except OSError as exc:
        raise ValueError(
            f"Could not resolve LLM host '{hostname}' while allow_remote is false: {exc}"
        ) from exc
    ips = list(dict.fromkeys(str(info[4][0]) for info in infos))
    if not ips:
        raise ValueError(f"LLM host '{hostname}' resolved to no addresses")
    return ips


def validate_llm_host(
    llm: LlmConfig,
    *,
    resolver: HostResolver | None = None,
) -> None:
    """Enforce loopback or private-LAN host policy unless `allow_remote` is True.

    Raises:
        ValueError: If `base_url` is malformed or resolves outside private networks
            while `allow_remote` is False.
    """
    parsed = urlparse(llm.base_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(
            f"Invalid LLM base_url '{llm.base_url}': must be an http(s) URL with a hostname"
        )

    if llm.allow_remote:
        return

    host = parsed.hostname.lower().rstrip(".")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        is_literal_ip = False
    else:
        is_literal_ip = True

    if is_literal_ip:
        if not _is_private_or_loopback(host):
            raise ValueError(
                f"LLM host '{host}' is not loopback or a private LAN IP "
                "(set allow_remote: true to opt in)"
            )
        return

    if host == "localhost" and resolver is None:
        return

    resolve_fn = resolver if resolver is not None else _default_resolve_host
    resolved_ips = resolve_fn(host)
    if not resolved_ips:
        raise ValueError(f"LLM host '{host}' resolved to no addresses")

    for ip_str in resolved_ips:
        try:
            allowed = _is_private_or_loopback(ip_str)
        except ValueError as exc:
            raise ValueError(
                f"LLM host '{host}' resolved to invalid IP '{ip_str}'"
            ) from exc
        if not allowed:
            raise ValueError(
                f"LLM host '{host}' resolves to non-private IP '{ip_str}' "
                "(set allow_remote: true to opt in)"
            )


def resolve_data_dir(data_dir: Path | None = None) -> Path:
    """Resolve the active data directory from CLI flag, env var, or default.

    Precedence: explicit `data_dir` > `$JOBHUNT_DATA_DIR` > `./user_data`.
    """
    if data_dir is not None:
        return data_dir
    env_dir = os.environ.get(DATA_DIR_ENV_VAR, "").strip()
    if env_dir:
        return Path(env_dir)
    return DEFAULT_DATA_DIR


def _make_yaml() -> YAML:
    """Create a round-trip `ruamel.yaml` instance matching project formatting."""
    yaml = YAML(typ="rt")
    yaml.preserve_quotes = True
    yaml.indent(mapping=2, sequence=4, offset=2)
    return yaml


def _load_yaml_mapping(path: Path) -> dict[str, Any]:
    """Load a YAML file and verify its root node is a mapping."""
    if not path.is_file():
        raise FileNotFoundError(f"Required data file not found: {path}")
    yaml = _make_yaml()
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.load(fh)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"Expected a YAML mapping at root of {path}")
    return data


def _extract_list_section(path: Path, key: str) -> list[Any]:
    """Read a YAML file containing a single top-level list section under `key`."""
    raw = _load_yaml_mapping(path)
    extra_keys = set(raw.keys()) - {key}
    if extra_keys:
        raise ValueError(
            f"Unexpected top-level keys in {path.name}: {', '.join(sorted(extra_keys))} "
            f"(expected only '{key}')"
        )
    if key not in raw:
        raise ValueError(f"Missing required top-level key '{key}' in {path.name}")
    items = raw[key]
    if items is None:
        return []
    if not isinstance(items, list):
        raise ValueError(f"Expected '{key}' in {path.name} to be a list")
    return list(items)


def load_datastore(
    data_dir: Path,
    *,
    resolver: HostResolver | None = None,
) -> DataStore:
    """Load and validate config, companies, leads, and interactions from YAML files."""
    config_raw = _load_yaml_mapping(data_dir / "config.yaml")
    companies_raw = _extract_list_section(data_dir / "companies.yaml", "companies")
    leads_raw = _extract_list_section(data_dir / "leads.yaml", "leads")
    interactions_raw = _extract_list_section(data_dir / "interactions.yaml", "interactions")

    payload = {
        "config": config_raw,
        "companies": companies_raw,
        "leads": leads_raw,
        "interactions": interactions_raw,
    }
    return DataStore.model_validate(payload, context={"resolver": resolver})


def append_interaction(data_dir: Path, interaction: Interaction) -> None:
    """Append a validated interaction to `interactions.yaml`, preserving comments.

    Validates cross-references against the current datastore before writing,
    omits fields whose value is `None`, and replaces the file atomically.
    """
    store = load_datastore(data_dir)
    DataStore.model_validate(
        {
            "config": store.config,
            "companies": store.companies,
            "leads": store.leads,
            "interactions": [*store.interactions, interaction],
        }
    )

    target = data_dir / "interactions.yaml"
    yaml = _make_yaml()
    with target.open("r", encoding="utf-8") as fh:
        doc = yaml.load(fh)
    if doc is None:
        doc = {"interactions": []}
    if not isinstance(doc, dict) or "interactions" not in doc:
        raise ValueError(f"Missing required top-level key 'interactions' in {target.name}")

    entry = interaction.model_dump(mode="json", exclude_none=True)
    if doc["interactions"] is None:
        doc["interactions"] = [entry]
    else:
        doc["interactions"].append(entry)

    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=data_dir,
            prefix=".interactions-",
            suffix=".yaml.tmp",
            delete=False,
        ) as tmp_file:
            tmp_path = Path(tmp_file.name)
            yaml.dump(doc, tmp_file)
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink()
        raise
