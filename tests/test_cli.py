"""CLI integration tests for validate, status, log, and offline fetch orchestration."""

from __future__ import annotations

import json
import shutil
from io import StringIO
from pathlib import Path

import httpx
import pytest
from rich.console import Console
from typer.testing import CliRunner

from jobhunt.cli import app, render_fetch_results, run_fetch
from jobhunt.filters import load_postings_cache
from jobhunt.models import load_datastore

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples"
runner = CliRunner()


def _copy_examples(tmp_path: Path) -> Path:
    dest = tmp_path / "data"
    shutil.copytree(EXAMPLES_DIR, dest)
    return dest


def test_cli_validate_succeeds_on_examples() -> None:
    result = runner.invoke(app, ["--data-dir", str(EXAMPLES_DIR), "validate"])
    assert result.exit_code == 0
    assert "Valid dataset" in result.stdout
    assert "4 companies" in result.stdout


def test_cli_validate_fails_on_broken_yaml(tmp_path: Path) -> None:
    data_dir = _copy_examples(tmp_path)
    (data_dir / "config.yaml").write_text("weekly_target: 3\nstale_days: 14\nbad: 1\n")
    result = runner.invoke(app, ["--data-dir", str(data_dir), "validate"])
    assert result.exit_code == 1


def test_cli_status_renders_expected_sections() -> None:
    result = runner.invoke(app, ["--data-dir", str(EXAMPLES_DIR), "status", "--weeks", "4"])
    assert result.exit_code == 0
    assert "Weekly cadence" in result.stdout
    assert "Active leads" in result.stdout
    assert "incom-logistics-2026" in result.stdout
    assert "bespin-energy" in result.stdout


def test_cli_log_appends_entry_and_rejects_unknown_company(tmp_path: Path) -> None:
    data_dir = _copy_examples(tmp_path)

    ok = runner.invoke(
        app,
        [
            "--data-dir",
            str(data_dir),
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

    store = load_datastore(data_dir)
    assert len(store.interactions) == 6
    assert store.interactions[-1].company_id == "bespin-energy"
    assert store.interactions[-1].lead_id is None

    bad = runner.invoke(
        app,
        [
            "--data-dir",
            str(data_dir),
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
    assert len(load_datastore(data_dir).interactions) == 6


def test_cli_fetch_unknown_company_exits_nonzero() -> None:
    result = runner.invoke(
        app,
        ["--data-dir", str(EXAMPLES_DIR), "fetch", "--company", "does-not-exist"],
    )
    assert result.exit_code == 1


def test_run_fetch_offline_caches_matches_and_renders_json_and_table(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    data_dir = _copy_examples(tmp_path)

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

    client = httpx.Client(transport=httpx.MockTransport(handler))
    filtered, errors = run_fetch(data_dir, client=client)

    assert len(filtered) == 1
    assert filtered[0].posting.posting_id == "gh-101"
    assert filtered[0].location_tier == "preferred"
    assert len(errors) == 1
    assert errors[0].company_id == "mon-calamari-shipyards"

    # Cache holds only the matched unlogged posting; leads.yaml is untouched.
    cached = load_postings_cache(data_dir / "cache" / "postings.json")
    assert [p.posting_id for p in cached] == ["gh-101"]
    assert len(load_datastore(data_dir).leads) == 4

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
