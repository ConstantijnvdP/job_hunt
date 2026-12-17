"""Tests for Pydantic models, cross-file validation, LLM host policy, and YAML I/O."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from jobhunt.models import (
    DATA_DIR_ENV_VAR,
    DEFAULT_DATA_DIR,
    Company,
    Config,
    DataStore,
    Interaction,
    Lead,
    LlmConfig,
    append_interaction,
    load_datastore,
    resolve_data_dir,
    validate_llm_host,
)


def test_load_examples_datastore(examples_dir: Path) -> None:
    store = load_datastore(examples_dir)
    assert store.config.weekly_target == 3
    assert len(store.companies) == 4
    assert len(store.leads) == 4
    assert len(store.interactions) == 5

    companies_by_id = {c.id: c for c in store.companies}
    assert companies_by_id["incom-corp"].work_mode == ["in-person"]
    assert companies_by_id["bespin-energy"].work_mode == ["hybrid", "remote"]


def test_unknown_yaml_key_rejected() -> None:
    with pytest.raises(ValidationError, match="extra_forbidden"):
        Config.model_validate({"weekly_target": 3, "stale_days": 14, "typo_key": True})


def test_invalid_enum_and_date_rejected() -> None:
    with pytest.raises(ValidationError, match="size"):
        Company.model_validate(
            {
                "id": "sienar",
                "name": "Sienar Fleet Systems",
                "sector": "aerospace",
                "size": "huge",
                "priority": "high",
                "careers_url": "https://sienar.example/careers",
            }
        )

    with pytest.raises(ValidationError, match="added"):
        Lead.model_validate(
            {
                "id": "sienar-1",
                "company_id": "sienar",
                "title": "Systems Engineer",
                "url": "https://sienar.example/jobs/1",
                "location": "Coruscant",
                "stage": "applied",
                "source": "ats",
                "added": "not-a-date",
            }
        )


def test_work_mode_single_and_multi_value_validation() -> None:
    base_company = {
        "id": "sienar",
        "name": "Sienar Fleet Systems",
        "sector": "aerospace",
        "size": "200-1000",
        "priority": "high",
        "careers_url": "https://sienar.example/careers",
    }
    base_lead = {
        "id": "sienar-1",
        "company_id": "sienar",
        "title": "Systems Engineer",
        "url": "https://sienar.example/jobs/1",
        "location": "Coruscant",
        "stage": "applied",
        "source": "ats",
        "added": "2026-12-10",
    }

    # Default normalizes to a one-element sequence.
    assert Company.model_validate(base_company).work_mode == ["unknown"]
    assert Lead.model_validate(base_lead).work_mode == ["unknown"]

    # Single string normalizes to a one-element sequence.
    assert Company.model_validate({**base_company, "work_mode": "hybrid"}).work_mode == ["hybrid"]
    assert Lead.model_validate({**base_lead, "work_mode": "remote"}).work_mode == ["remote"]

    # Multi-value sequences preserve order.
    assert Company.model_validate(
        {**base_company, "work_mode": ["hybrid", "remote"]}
    ).work_mode == ["hybrid", "remote"]
    assert Lead.model_validate(
        {**base_lead, "work_mode": ("in-person", "hybrid")}
    ).work_mode == ["in-person", "hybrid"]

    # Empty lists, duplicates, mixed unknown, and invalid values are rejected.
    for payload in (base_company, base_lead):
        model_cls = Company if payload is base_company else Lead
        with pytest.raises(ValidationError, match="at least one value"):
            model_cls.model_validate({**payload, "work_mode": []})
        with pytest.raises(ValidationError, match="Duplicate entries"):
            model_cls.model_validate({**payload, "work_mode": ["hybrid", "hybrid"]})
        with pytest.raises(ValidationError, match="cannot combine 'unknown'"):
            model_cls.model_validate({**payload, "work_mode": ["hybrid", "unknown"]})
        with pytest.raises(ValidationError, match="work_mode"):
            model_cls.model_validate({**payload, "work_mode": "onsite"})
        with pytest.raises(ValidationError, match="work_mode"):
            model_cls.model_validate({**payload, "work_mode": ["hybrid", "onsite"]})


def test_cross_file_validation_errors(examples_dir: Path) -> None:
    base = load_datastore(examples_dir)

    # Duplicate company ID
    with pytest.raises(ValidationError, match="Duplicate company IDs"):
        DataStore.model_validate(
            {
                "config": base.config,
                "companies": [*base.companies, base.companies[0]],
                "leads": base.leads,
                "interactions": base.interactions,
            }
        )

    # Duplicate lead ID
    with pytest.raises(ValidationError, match="Duplicate lead IDs"):
        DataStore.model_validate(
            {
                "config": base.config,
                "companies": base.companies,
                "leads": [*base.leads, base.leads[0]],
                "interactions": base.interactions,
            }
        )

    # Lead referencing missing company
    bad_lead = base.leads[0].model_copy(update={"id": "bad-lead", "company_id": "unknown-corp"})
    with pytest.raises(ValidationError, match="unknown company_id"):
        DataStore.model_validate(
            {
                "config": base.config,
                "companies": base.companies,
                "leads": [*base.leads, bad_lead],
                "interactions": base.interactions,
            }
        )

    # Interaction referencing missing company
    bad_company_interaction = Interaction(
        date=date(2026, 12, 15),
        kind="outreach",
        company_id="unknown-corp",
        summary="Intro note.",
    )
    with pytest.raises(ValidationError, match="unknown company_id"):
        DataStore.model_validate(
            {
                "config": base.config,
                "companies": base.companies,
                "leads": base.leads,
                "interactions": [*base.interactions, bad_company_interaction],
            }
        )

    # Interaction referencing missing lead
    bad_interaction = Interaction(
        date=date(2026, 12, 15),
        kind="call",
        company_id="incom-corp",
        lead_id="does-not-exist",
        summary="Check-in call.",
    )
    with pytest.raises(ValidationError, match="unknown lead_id"):
        DataStore.model_validate(
            {
                "config": base.config,
                "companies": base.companies,
                "leads": base.leads,
                "interactions": [*base.interactions, bad_interaction],
            }
        )

    # Interaction whose company_id disagrees with lead.company_id
    mismatched = Interaction(
        date=date(2026, 12, 15),
        kind="call",
        company_id="kuat-drive-yards",
        lead_id="incom-fleet-ops-2026",
        summary="Mismatched company and lead.",
    )
    with pytest.raises(ValidationError, match="belongs to 'incom-corp'"):
        DataStore.model_validate(
            {
                "config": base.config,
                "companies": base.companies,
                "leads": base.leads,
                "interactions": [*base.interactions, mismatched],
            }
        )


@pytest.mark.parametrize(
    "base_url",
    [
        "http://localhost:11434/v1",
        "http://127.0.0.1:11434/v1",
        "http://[::1]:11434/v1",
        "http://10.0.0.42:11434/v1",
        "http://172.16.5.9:11434/v1",
        "http://192.168.1.50:11434/v1",
        "http://[fd12:3456:789a::1]:11434/v1",
    ],
)
def test_validate_llm_host_allows_private_and_loopback(base_url: str) -> None:
    cfg = LlmConfig(base_url=base_url, model="qwen2.5:14b", allow_remote=False)
    validate_llm_host(cfg)


@pytest.mark.parametrize(
    ("base_url", "expected_error"),
    [
        ("https://8.8.8.8/v1", "not loopback or a private LAN IP"),
        ("http://169.254.169.254/latest", "not loopback or a private LAN IP"),
        ("http://0.0.0.0:11434/v1", "not loopback or a private LAN IP"),
        ("http://[::ffff:8.8.8.8]:11434/v1", "not loopback or a private LAN IP"),
        ("ftp://127.0.0.1/v1", "Invalid LLM base_url"),
        ("not-a-url", "Invalid LLM base_url"),
    ],
)
def test_validate_llm_host_rejects_public_or_unsafe(base_url: str, expected_error: str) -> None:
    cfg = LlmConfig(base_url=base_url, model="qwen2.5:14b", allow_remote=False)
    with pytest.raises(ValueError, match=expected_error):
        validate_llm_host(cfg)


def test_validate_llm_host_resolver_and_remote_opt_in() -> None:
    lan_cfg = LlmConfig(base_url="http://ollama.lan:11434/v1", model="qwen2.5:14b")
    validate_llm_host(lan_cfg, resolver=lambda _host: ["192.168.1.99"])

    public_cfg = LlmConfig(base_url="https://api.example.com/v1", model="gpt-4o-mini")
    with pytest.raises(ValueError, match="non-private IP"):
        validate_llm_host(public_cfg, resolver=lambda _host: ["93.184.216.34"])

    # Mixed resolution (one private, one public) must still be rejected.
    with pytest.raises(ValueError, match="non-private IP"):
        validate_llm_host(public_cfg, resolver=lambda _host: ["192.168.1.10", "93.184.216.34"])

    remote_cfg = LlmConfig(
        base_url="https://api.example.com/v1",
        model="gpt-4o-mini",
        allow_remote=True,
    )
    validate_llm_host(remote_cfg)


def test_resolve_data_dir_precedence(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv(DATA_DIR_ENV_VAR, raising=False)
    assert resolve_data_dir() == DEFAULT_DATA_DIR

    env_path = tmp_path / "env_data"
    monkeypatch.setenv(DATA_DIR_ENV_VAR, str(env_path))
    assert resolve_data_dir() == env_path

    cli_path = tmp_path / "cli_data"
    assert resolve_data_dir(cli_path) == cli_path


def test_append_interaction_preserves_comments_and_omits_none(examples_copy: Path) -> None:
    entry = Interaction(
        date=date(2026, 12, 16),
        kind="follow-up",
        company_id="incom-corp",
        summary="Sent thank-you note after hangar review.",
    )
    append_interaction(examples_copy, entry)

    raw_text = (examples_copy / "interactions.yaml").read_text(encoding="utf-8")
    assert "# Fictional weekly activity log" in raw_text
    assert "lead_id: null" not in raw_text
    assert "person: null" not in raw_text

    reloaded = load_datastore(examples_copy)
    assert len(reloaded.interactions) == 6
    last = reloaded.interactions[-1]
    assert last.date == date(2026, 12, 16)
    assert last.kind == "follow-up"
    assert last.lead_id is None
    assert last.person is None


def test_append_interaction_rejects_invalid_company_without_modifying_file(
    examples_copy: Path,
) -> None:
    before = (examples_copy / "interactions.yaml").read_text(encoding="utf-8")

    bad_entry = Interaction(
        date=date(2026, 12, 16),
        kind="outreach",
        company_id="nonexistent-corp",
        summary="Should not be written.",
    )
    with pytest.raises(ValidationError, match="unknown company_id"):
        append_interaction(examples_copy, bad_entry)

    assert (examples_copy / "interactions.yaml").read_text(encoding="utf-8") == before


def test_top_level_typo_in_list_yaml_rejected(examples_copy: Path) -> None:
    (examples_copy / "leads.yaml").write_text("leeds: []\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Unexpected top-level keys"):
        load_datastore(examples_copy)


def test_load_datastore_enforces_llm_host_policy(examples_copy: Path) -> None:
    cfg_path = examples_copy / "config.yaml"
    base_cfg = cfg_path.read_text(encoding="utf-8")

    cfg_path.write_text(
        base_cfg
        + "\nllm:\n  base_url: http://ollama.lan:11434/v1\n  model: qwen2.5:14b\n",
        encoding="utf-8",
    )
    loaded = load_datastore(examples_copy, resolver=lambda _host: ["192.168.1.50"])
    assert loaded.config.llm is not None
    assert loaded.config.llm.allow_remote is False

    with pytest.raises(ValidationError, match="non-private IP"):
        load_datastore(examples_copy, resolver=lambda _host: ["93.184.216.34"])
