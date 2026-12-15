"""CLI integration tests for validate, status, log, and offline fetch orchestration."""

from __future__ import annotations

import json
from io import StringIO
from pathlib import Path

import httpx
import pytest
from rich.console import Console
from typer.testing import CliRunner

from jobhunt.cli import app, render_fetch_results, run_fetch
from jobhunt.filters import load_postings_cache
from jobhunt.models import load_datastore

runner = CliRunner()


def test_cli_validate_succeeds_on_examples(examples_dir: Path) -> None:
    result = runner.invoke(app, ["--data-dir", str(examples_dir), "validate"])
    assert result.exit_code == 0
    assert "Valid dataset" in result.stdout
    assert "4 companies" in result.stdout


def test_cli_validate_fails_on_broken_yaml(examples_copy: Path) -> None:
    (examples_copy / "config.yaml").write_text("weekly_target: 3\nstale_days: 14\nbad: 1\n")
    result = runner.invoke(app, ["--data-dir", str(examples_copy), "validate"])
    assert result.exit_code == 1
    assert "Validation failed" in result.output
    assert "bad" in result.output


def test_cli_status_renders_expected_sections(examples_dir: Path) -> None:
    result = runner.invoke(app, ["--data-dir", str(examples_dir), "status", "--weeks", "4"])
    assert result.exit_code == 0
    assert "Weekly cadence" in result.stdout
    assert "Active leads" in result.stdout
    assert "incom-logistics-2026" in result.stdout
    assert "bespin-energy" in result.stdout


def test_cli_log_appends_entry_and_rejects_unknown_company(examples_copy: Path) -> None:
    ok = runner.invoke(
        app,
        [
            "--data-dir",
            str(examples_copy),
            "log",
            "--kind",
            "coffee-chat",
            "--company",
            "bespin-energy",
            "--person",
            "Lando Calrissian",
            "--date",
            "2026-12-15",
            "--summary",
            "Discussed platform telemetry operations.",
            "--signal",
            "Transparent about relocation terms.",
        ],
    )
    assert ok.exit_code == 0
    assert "Logged coffee-chat on 2026-12-15" in ok.stdout

    store = load_datastore(examples_copy)
    assert len(store.interactions) == 6
    assert store.interactions[-1].company_id == "bespin-energy"
    assert store.interactions[-1].lead_id is None

    bad = runner.invoke(
        app,
        [
            "--data-dir",
            str(examples_copy),
            "log",
            "--kind",
            "outreach",
            "--company",
            "unknown-guild",
            "--summary",
            "Should fail validation.",
        ],
    )
    assert bad.exit_code == 1
    assert "unknown-guild" in bad.output
    assert len(load_datastore(examples_copy).interactions) == 6


def test_cli_fetch_unknown_company_exits_nonzero(examples_dir: Path) -> None:
    result = runner.invoke(
        app,
        ["--data-dir", str(examples_dir), "fetch", "--company", "does-not-exist"],
    )
    assert result.exit_code == 1
    assert "Unknown company ID 'does-not-exist'" in result.output


def test_run_fetch_offline_caches_matches_and_renders_json_and_table(
    examples_copy: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "greenhouse" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": "gh-101",
                            "title": "Flight Navigation Engineer",
                            "location": {"name": "Coruscant"},
                            "absolute_url": "https://incom.example/jobs/gh-101",
                            "departments": [{"name": "Navigation"}],
                            "content": "<p>Build navigation tools.</p>",
                        },
                        {
                            "id": "gh-102",
                            "title": "Senior Starship Operations Engineer",
                            "location": {"name": "Coruscant"},
                            "absolute_url": "https://incom.example/jobs/t65",  # already in leads
                            "departments": [],
                            "content": "<p>Duplicate lead.</p>",
                        },
                        {
                            "id": "gh-103",
                            "title": "Sales Intern",
                            "location": {"name": "Coruscant"},
                            "absolute_url": "https://incom.example/jobs/gh-103",
                            "departments": [],
                            "content": "<p>Excluded title.</p>",
                        },
                    ]
                },
            )
        if "lever" in str(request.url):
            return httpx.Response(500, text="Server error")
        return httpx.Response(200, json={"jobs": []})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        filtered, errors = run_fetch(examples_copy, client=client)

    assert len(filtered) == 1
    assert filtered[0].posting.posting_id == "gh-101"
    assert filtered[0].location_tier == "preferred"
    assert len(errors) == 1
    assert errors[0].company_id == "mon-calamari-shipyards"

    # Cache holds only the matched unlogged posting; leads.yaml is untouched.
    cached = load_postings_cache(examples_copy / "cache" / "postings.json")
    assert [p.posting_id for p in cached] == ["gh-101"]
    assert len(load_datastore(examples_copy).leads) == 4

    # JSON output is valid JSON
    render_fetch_results(filtered, output_format="json")
    json_out = json.loads(capsys.readouterr().out)
    assert len(json_out) == 1
    assert json_out[0]["posting_id"] == "gh-101"
    assert json_out[0]["location_tier"] == "preferred"

    # Table output renders posting details
    buf = StringIO()
    render_fetch_results(filtered, output_format="table", out_console=Console(file=buf, width=120))
    table_text = buf.getvalue()
    assert "Flight Navigation Engineer" in table_text
    assert "preferred" in table_text


def test_run_fetch_single_company_and_no_cache(examples_copy: Path) -> None:
    requested_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_urls.append(str(request.url))
        return httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "id": "gh-201",
                        "title": "Hangar Systems Engineer",
                        "location": {"name": "Coruscant"},
                        "absolute_url": "https://incom.example/jobs/gh-201",
                        "departments": [],
                        "content": "<p>Operate hangars.</p>",
                    }
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        filtered, errors = run_fetch(
            examples_copy,
            company="incom-corp",
            no_cache=True,
            client=client,
        )

    assert len(requested_urls) == 1
    assert "greenhouse" in requested_urls[0]
    assert errors == []
    assert [fp.posting.posting_id for fp in filtered] == ["gh-201"]
    assert not (examples_copy / "cache" / "postings.json").exists()
