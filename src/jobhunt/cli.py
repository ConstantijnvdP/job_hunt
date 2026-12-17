"""Typer CLI entrypoint for jobhunt."""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Literal

import httpx
import typer
from pydantic import ValidationError
from rich.console import Console
from rich.table import Table
from ruamel.yaml import YAMLError

from jobhunt.ats import FetchError, fetch_all_boards
from jobhunt.filters import FilteredPosting, filter_postings, save_postings_cache
from jobhunt.llm import LlmError
from jobhunt.models import (
    DataStore,
    Interaction,
    InteractionKind,
    append_interaction,
    load_datastore,
    resolve_data_dir,
)
from jobhunt.reporting import StatusReport, build_status_report
from jobhunt.synthesize import SynthesisResult, run_synthesize
from jobhunt.triage import TriageBatchResult, run_triage

OutputFormat = Literal["table", "json"]

app = typer.Typer(
    name="jobhunt",
    help="Plaintext-first CLI for tracking a targeted job search.",
    no_args_is_help=True,
)
console = Console()
err_console = Console(stderr=True)


def _get_data_dir(ctx: typer.Context) -> Path:
    """Return the resolved data directory stored on the Typer context."""
    raw_dir: Path | None = ctx.obj
    return resolve_data_dir(raw_dir)


def _format_validation_error(exc: ValidationError) -> str:
    """Format a Pydantic ValidationError into concise, readable lines."""
    lines: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", ())) or "<root>"
        lines.append(f"  - {loc}: {err['msg']}")
    return "\n".join(lines)


def _load_or_exit(data_dir: Path) -> DataStore:
    """Load the datastore or print a clear error to stderr and exit non-zero."""
    try:
        return load_datastore(data_dir)
    except ValidationError as exc:
        err_console.print(f"[red]Validation failed for {data_dir}:[/red]")
        err_console.print(_format_validation_error(exc))
        raise typer.Exit(code=1) from exc
    except (FileNotFoundError, ValueError, YAMLError) as exc:
        err_console.print(f"[red]Error loading {data_dir}:[/red] {exc}")
        raise typer.Exit(code=1) from exc


def run_fetch(
    data_dir: Path,
    *,
    company: str | None = None,
    all_locations: bool = False,
    no_cache: bool = False,
    client: httpx.Client | None = None,
) -> tuple[list[FilteredPosting], list[FetchError]]:
    """Load datastore, poll ATS boards, filter matches, and optionally cache them."""
    store = load_datastore(data_dir)
    companies = store.companies
    if company is not None:
        companies = [c for c in store.companies if c.id == company]
        if not companies:
            raise ValueError(f"Unknown company ID '{company}' in companies.yaml")

    raw_postings, errors = fetch_all_boards(companies, client=client)
    filtered = filter_postings(
        raw_postings,
        store.config,
        store.leads,
        include_all_locations=all_locations,
    )

    if not no_cache:
        cache_path = data_dir / "cache" / "postings.json"
        save_postings_cache(cache_path, [item.posting for item in filtered])

    return filtered, errors


def render_fetch_results(
    filtered: list[FilteredPosting],
    *,
    output_format: OutputFormat,
    out_console: Console | None = None,
) -> None:
    """Render filtered postings as a Rich table or machine-readable JSON."""
    if output_format == "json":
        payload = [
            {
                "location_tier": item.location_tier,
                **item.posting.model_dump(mode="json"),
            }
            for item in filtered
        ]
        typer.echo(json.dumps(payload, indent=2))
        return

    target_console = out_console if out_console is not None else console
    if not filtered:
        target_console.print("No new matching postings found.")
        return

    table = Table(title=f"Matched postings ({len(filtered)})")
    table.add_column("Tier", style="cyan")
    table.add_column("Company", style="bold")
    table.add_column("Title")
    table.add_column("Location")
    table.add_column("URL", overflow="fold")

    for item in filtered:
        p = item.posting
        table.add_row(item.location_tier, p.company_id, p.title, p.location, p.url)

    target_console.print(table)


def render_status_report(
    report: StatusReport,
    *,
    stale_days: int,
    out_console: Console | None = None,
) -> None:
    """Render weekly cadence, active leads, stale nudges, and untouched companies."""
    target_console = out_console if out_console is not None else console

    cadence_table = Table(title=f"Weekly cadence (as of {report.as_of.isoformat()})")
    cadence_table.add_column("Week", style="cyan")
    cadence_table.add_column("Week start")
    cadence_table.add_column("Count / Target", justify="right")
    cadence_table.add_column("Breakdown")

    for week in report.weeks:
        label = f"{week.iso_year}-W{week.iso_week:02d}"
        status_style = "green" if week.total >= week.target else "yellow"
        count_str = f"[{status_style}]{week.total} / {week.target}[/{status_style}]"
        breakdown = (
            ", ".join(f"{kind}={count}" for kind, count in week.by_kind.items())
            if week.by_kind
            else "-"
        )
        cadence_table.add_row(label, week.week_start.isoformat(), count_str, breakdown)
    target_console.print(cadence_table)

    leads_table = Table(title="Active leads")
    leads_table.add_column("Stage", style="cyan")
    leads_table.add_column("Company", style="bold")
    leads_table.add_column("Title")
    leads_table.add_column("Next action")

    has_active = False
    for stage, stage_leads in report.active_leads_by_stage.items():
        for lead in stage_leads:
            has_active = True
            next_action = lead.next_action.strip() or "[yellow](missing)[/yellow]"
            leads_table.add_row(stage, lead.company_id, lead.title, next_action)

    if has_active:
        target_console.print(leads_table)
    else:
        target_console.print("Active leads: none.")

    if report.stale_leads:
        stale_table = Table(title=f"Needs attention (>{stale_days}d stale or missing next_action)")
        stale_table.add_column("Lead", style="bold", no_wrap=True)
        stale_table.add_column("Company", overflow="fold")
        stale_table.add_column("Stage", no_wrap=True)
        stale_table.add_column("Last activity", no_wrap=True)
        stale_table.add_column("Days", justify="right", no_wrap=True)
        stale_table.add_column("Reason", style="yellow", overflow="fold")

        for item in report.stale_leads:
            reasons: list[str] = []
            if item.days_stale > stale_days:
                reasons.append(f">{stale_days}d untouched")
            if item.missing_next_action:
                reasons.append("missing next_action")
            stale_table.add_row(
                item.lead.id,
                item.lead.company_id,
                item.lead.stage,
                item.last_activity.isoformat(),
                str(item.days_stale),
                ", ".join(reasons),
            )
        target_console.print(stale_table)
    else:
        target_console.print("Stale leads: none.")

    if report.untouched_high_priority:
        names = ", ".join(f"{c.name} ({c.id})" for c in report.untouched_high_priority)
        target_console.print(f"Untouched high-priority companies: {names}")
    else:
        target_console.print("Untouched high-priority companies: none.")


def render_triage_results(
    batch: TriageBatchResult,
    *,
    out_console: Console | None = None,
    err_out_console: Console | None = None,
) -> None:
    """Render triage warnings, summary counts, and written brief paths."""
    target_out = out_console if out_console is not None else console
    target_err = err_out_console if err_out_console is not None else err_console

    for err in batch.errors:
        target_err.print(
            f"[yellow]Warning:[/yellow] failed to triage {err.company_id}/{err.posting_id} "
            f"({err.title}): {err.message}"
        )

    fallbacks = sum(1 for item in batch.outcomes if item.used_fallback)
    target_out.print(
        f"Triaged {len(batch.outcomes)} posting(s) "
        f"(skipped {batch.skipped_count} cached, {fallbacks} raw fallback, "
        f"{len(batch.errors)} error(s))."
    )
    for item in batch.outcomes:
        suffix = " [yellow](raw fallback)[/yellow]" if item.used_fallback else ""
        target_out.print(f"  - {item.brief_path}{suffix}", soft_wrap=True)


def render_synthesis_result(
    result: SynthesisResult,
    *,
    out_console: Console | None = None,
) -> None:
    """Render candidate `profile.md` update suggestions or an empty-window notice."""
    target_out = out_console if out_console is not None else console
    if result.interaction_count == 0:
        target_out.print(
            f"No interactions found in the last {result.weeks} week(s); nothing to synthesize."
        )
        return
    typer.echo(result.markdown)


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
    data_dir = _get_data_dir(ctx)
    store = _load_or_exit(data_dir)
    console.print(
        f"[green]Valid dataset[/green] at {data_dir}: "
        f"{len(store.companies)} companies, "
        f"{len(store.leads)} leads, "
        f"{len(store.interactions)} interactions."
    )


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
    data_dir = _get_data_dir(ctx)
    try:
        filtered, errors = run_fetch(
            data_dir,
            company=company,
            all_locations=all_locations,
            no_cache=no_cache,
        )
    except ValidationError as exc:
        err_console.print(f"[red]Validation failed for {data_dir}:[/red]")
        err_console.print(_format_validation_error(exc))
        raise typer.Exit(code=1) from exc
    except (FileNotFoundError, ValueError, YAMLError) as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    for err in errors:
        err_console.print(
            f"[yellow]Warning:[/yellow] failed to fetch {err.company_id} "
            f"({err.provider}/{err.board}): {err.message}"
        )

    render_fetch_results(filtered, output_format=output_format)


@app.command()
def status(
    ctx: typer.Context,
    weeks: Annotated[
        int,
        typer.Option("--weeks", min=1, help="Number of recent ISO weeks to display."),
    ] = 4,
) -> None:
    """Print weekly cadence, active leads by stage, stale-lead nudges, and untouched priorities."""
    data_dir = _get_data_dir(ctx)
    store = _load_or_exit(data_dir)
    report = build_status_report(store, weeks=weeks)
    render_status_report(report, stale_days=store.config.stale_days)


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
    data_dir = _get_data_dir(ctx)
    interaction = Interaction(
        date=entry_date.date() if entry_date is not None else date.today(),
        kind=kind,
        company_id=company,
        lead_id=lead,
        person=person,
        summary=summary,
        rubric_signal=signal,
    )
    try:
        append_interaction(data_dir, interaction)
    except ValidationError as exc:
        err_console.print(f"[red]Validation failed for {data_dir}:[/red]")
        err_console.print(_format_validation_error(exc))
        raise typer.Exit(code=1) from exc
    except (FileNotFoundError, ValueError, YAMLError) as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    console.print(
        f"[green]Logged[/green] {interaction.kind} on {interaction.date.isoformat()} "
        f"to {data_dir / 'interactions.yaml'}."
    )


@app.command()
def triage(
    ctx: typer.Context,
    limit: Annotated[
        int | None,
        typer.Option("--limit", min=1, help="Maximum number of new postings to triage this run."),
    ] = None,
    force: Annotated[
        bool,
        typer.Option("--force", help="Re-triage postings even if a cached brief already exists."),
    ] = False,
) -> None:
    """Triage cached postings against profile.md and write Markdown briefs to cache/triage/."""
    data_dir = _get_data_dir(ctx)
    try:
        batch = run_triage(data_dir, limit=limit, force=force)
    except ValidationError as exc:
        err_console.print(f"[red]Validation failed for {data_dir}:[/red]")
        err_console.print(_format_validation_error(exc))
        raise typer.Exit(code=1) from exc
    except (FileNotFoundError, ValueError, YAMLError, LlmError) as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    render_triage_results(batch)


@app.command()
def synthesize(
    ctx: typer.Context,
    weeks: Annotated[
        int,
        typer.Option(
            "--weeks",
            min=1,
            help="Number of recent ISO weeks of interactions to include.",
        ),
    ] = 4,
) -> None:
    """Draft candidate profile.md updates from recent interactions without editing profile.md."""
    data_dir = _get_data_dir(ctx)
    try:
        result = run_synthesize(data_dir, weeks=weeks)
    except ValidationError as exc:
        err_console.print(f"[red]Validation failed for {data_dir}:[/red]")
        err_console.print(_format_validation_error(exc))
        raise typer.Exit(code=1) from exc
    except (FileNotFoundError, ValueError, YAMLError, LlmError) as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    render_synthesis_result(result)
