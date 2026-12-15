"""Typer CLI entrypoint for jobhunt."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

import typer
from rich.console import Console

from jobhunt.models import InteractionKind, resolve_data_dir

OutputFormat = Literal["table", "json"]

app = typer.Typer(
    name="jobhunt",
    help="Plaintext-first CLI for tracking a targeted job search.",
    no_args_is_help=True,
)
console = Console()


def _get_data_dir(ctx: typer.Context) -> Path:
    """Return the resolved data directory stored on the Typer context."""
    raw_dir: Path | None = ctx.obj
    return resolve_data_dir(raw_dir)


@app.callback()
def main(
    ctx: typer.Context,
    data_dir: Annotated[
        Path | None,
        typer.Option(
            "--data-dir",
            help="Path to user data directory (overrides JOBHUNT_DATA_DIR and ./user_data).",
        ),
    ] = None,
) -> None:
    """Configure shared CLI options before invoking a subcommand."""
    ctx.obj = data_dir


@app.command()
def validate(ctx: typer.Context) -> None:
    """Validate all YAML tracker files, schemas, cross-references, and LLM host policy."""
    raise NotImplementedError


@app.command()
def fetch(
    ctx: typer.Context,
    company: Annotated[
        str | None,
        typer.Option("--company", help="Poll only a single watchlisted company ID."),
    ] = None,
    all_locations: Annotated[
        bool,
        typer.Option(
            "--all-locations",
            help=(
                "Include postings outside preferred/secondary/exceptional tiers "
                "(still drops excluded)."
            ),
        ),
    ] = False,
    no_cache: Annotated[
        bool,
        typer.Option("--no-cache", help="Skip writing matched postings to cache/postings.json."),
    ] = False,
    output_format: Annotated[
        OutputFormat,
        typer.Option("--format", help="Output format for matched postings."),
    ] = "table",
) -> None:
    """Poll ATS boards, filter and deduplicate postings, cache matches, and print summary."""
    raise NotImplementedError


@app.command()
def status(
    ctx: typer.Context,
    weeks: Annotated[
        int,
        typer.Option("--weeks", min=1, help="Number of recent ISO weeks to display."),
    ] = 4,
) -> None:
    """Print weekly cadence, active leads by stage, stale-lead nudges, and untouched priorities."""
    raise NotImplementedError


@app.command()
def log(
    ctx: typer.Context,
    kind: Annotated[InteractionKind, typer.Option("--kind", help="Interaction category.")],
    summary: Annotated[str, typer.Option("--summary", help="Concise note on what happened.")],
    company: Annotated[
        str | None,
        typer.Option("--company", help="Related company ID from companies.yaml."),
    ] = None,
    lead: Annotated[
        str | None,
        typer.Option("--lead", help="Related lead ID from leads.yaml."),
    ] = None,
    person: Annotated[
        str | None,
        typer.Option("--person", help="Contact name."),
    ] = None,
    entry_date: Annotated[
        datetime | None,
        typer.Option(
            "--date",
            formats=["%Y-%m-%d"],
            help="Interaction date (YYYY-MM-DD); defaults to today.",
        ),
    ] = None,
    signal: Annotated[
        str | None,
        typer.Option("--signal", help="Green or red flag observed against profile.md."),
    ] = None,
) -> None:
    """Append a validated interaction to interactions.yaml while preserving comments."""
    raise NotImplementedError
