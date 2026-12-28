# Roadmap

Phase 1 is complete (see [README.md](../README.md) for current commands and privacy defaults). Each phase runs on its own branch while keeping all deterministic commands usable with no LLM configured.

## Phase 2: Company discovery and source hit-rate tracking

Phase 2 adds deterministic discovery of candidate companies from unstructured public feeds, writes matched signals to a hand-editable YAML review queue, and tracks per-source, per-query, and per-keyword hit rates (`fetched -> matched -> queued -> reviewed -> hit`) so low-signal sources and keywords can be tuned or dropped based on evidence. Location filtering and raw pre-filter signal caching are intentionally left out of Phase 2 so we can validate the core workflow first.

### Planned components

- **Config and data models ([models.py](../src/jobhunt/models.py))**:
  - Optional `discovery` block in `config.yaml` (existing Phase 1 configs stay valid unchanged; when present, `jobhunt validate` and all commands fail loudly if misconfigured):
    - `keywords`: required non-empty `include` list and optional `exclude` list (separate from ATS job-title rules).
    - `hn`: enabled flag and number of recent monthly "Who is hiring?" threads to poll (default `1`).
    - `bluesky`: enabled flag, non-empty `queries` list when enabled, `max_pages` (default `1`), and optional `handle_env` / `app_password_env` (required when `max_pages > 1`; credentials are read only from environment variables).
  - Strict Pydantic models for normalized signals (`DiscoverySignal`), review entries (`DiscoveryReview` with `matched_keywords`, `outcome: pending | hit | miss | duplicate`, optional `company`, and `note`), and per-run funnel counts (`DiscoveryRun`).
- **Source adapters (`discovery.py`)**:
  - **Hacker News (`hn_hiring`)**: Queries the public Algolia HN Search API for recent `author_whoishiring` monthly threads and top-level comments (`parent_id == thread_id`), converts HTML via `html_to_markdown` from [ats.py](../src/jobhunt/ats.py), and extracts outbound links.
  - **Bluesky (`bluesky`)**: Queries `public.api.bsky.app/xrpc/app.bsky.feed.searchPosts` for configured queries, extracts outbound URLs from post facets and external embeds, and supports optional App Password session auth for pagination.
  - Both adapters accept an injectable `httpx.Client` for offline `httpx.MockTransport` tests.
- **YAML storage and hit-rate tracking**:
  - Standardize all discovery files on YAML for early-stage iterability (revisiting JSONL only if volume later requires more speed, and deferring raw pre-filter signal caching to a separate PR):
    - `<data-dir>/discovery.yaml`: hand-editable review queue (`reviews:`). Users edit outcomes directly rather than through a review subcommand. `discover run` skips `(source, signal_id)` already present and appends newly matched signals with `matched_keywords`, readable block-scalar text (`text: |`), and `outcome: pending` via `ruamel.yaml` round-trip writes so existing edits and comments are preserved. Validated by `jobhunt validate` when present.
    - `<data-dir>/cache/discovery/runs.yaml`: per-run funnel log (`runs:` with `run_at`, `source`, `query`, `fetched`, `matched`, `queued`).
  - Hit-rate reporting aggregates `runs.yaml` and `discovery.yaml` by **source**, **source + query**, and **keyword**, printing raw counts alongside both rates:
    - `net_new_rate = hits / (hits + misses + duplicates)`
    - `precision = hits / (hits + misses)`
- **CLI additions ([cli.py](../src/jobhunt/cli.py))**:
  - `jobhunt discover run [--source hn|bluesky] [--limit N]`: fail loudly if `discovery:` is absent or has no enabled sources; otherwise poll configured sources, filter by `discovery.keywords`, deduplicate against `discovery.yaml`, cap total newly queued entries at `--limit N` when set (`queued <= matched`), update the run log and review queue, and print a concise summary.
  - `jobhunt discover stats`: print per-source, per-query, and per-keyword funnel counts and dual hit rates.
- **Reuse from Phase 1**:
  - Reuse `_StrictModel`, `KeywordRules`, and YAML loading helpers from [models.py](../src/jobhunt/models.py), extracting a shared atomic YAML writer from `append_interaction`.
  - Reuse `html_to_markdown` from [ats.py](../src/jobhunt/ats.py) and promote its HTTP client / ISO-datetime helpers for shared use.
  - Reuse keyword matching primitives in [filters.py](../src/jobhunt/filters.py) by adding a helper returning matched include keywords.

### Planned Phase 2 sequence

1. Scaffold discovery config/models, `discovery.py` source adapters, YAML review/run I/O, dual hit-rate and keyword stats aggregation, and `discover run` / `discover stats` CLI subcommands (pair).
2. Write offline unit and contract tests with `httpx.MockTransport` and fictional Star Wars fixtures, then implement and verify with `uv run pytest` and `uv run ruff check src tests` (delegate).
3. Smoke-test against live HN and Bluesky endpoints and review output quality and YAML editing ergonomics (pair).

## Phase 3: Culture-seed sources

Add user-curated RSS/Atom engineering blogs and craftsmanship-oriented community feeds (such as Lobste.rs) using the Phase 2 discovery and hit-rate tracking harness, where query and signal tuning takes more iteration.

## Phase 4: Optional LLM integration

Phase 4 adds optional triage, note synthesis, and discovery extraction on top of `<data-dir>/cache/postings.json`, `<data-dir>/discovery.yaml`, `<data-dir>/interactions.yaml`, and `<data-dir>/profile.md`, while keeping all deterministic commands usable without an LLM.

### Planned components

- **LLM client (`llm.py`)**: Speaks OpenAI-compatible `POST {base_url}/chat/completions`, calls `validate_llm_host` from [models.py](../src/jobhunt/models.py) before every request, reads credentials only from the env var named in `api_key_env`, and accepts an injectable `httpx.Client` for offline `httpx.MockTransport` tests.
- **Posting triage (`triage.py`)**: Reads `<data-dir>/cache/postings.json` and `<data-dir>/profile.md`. For each posting not yet cached under `<data-dir>/cache/triage/`, calls the configured LLM to produce a `TriageResult` (defined in [models.py](../src/jobhunt/models.py)) and writes a Markdown brief with a clean raw-text fallback when smaller local models emit imperfect JSON.
- **Profile synthesis (`synthesize.py`)**: Reads recent `interactions.yaml` entries alongside `profile.md` and drafts candidate updates to `profile.md` without editing it automatically.
- **Discovery extraction**: Optionally extracts structured company names, links, and culture signals from unstructured discovery posts (especially Bluesky and Phase 3 RSS feeds).
- **CLI additions**: `jobhunt triage` (with `--limit` and `--force`) and `jobhunt synthesize` (with `--weeks`).

### Deferred dependency decisions to revisit at Phase 4 start

- **`openai` Python SDK vs. raw `httpx`**: Revisit whether to keep raw `httpx` or adopt the official `openai` SDK (configured with a custom `httpx.Client` that still enforces `validate_llm_host`) for retries and backoff.
- **`json-repair`**: Revisit adding `json-repair` to salvage slightly malformed JSON from smaller local models (code fences, trailing commas) before falling back to raw text in `triage.py`.

### Planned Phase 4 sequence

1. Scaffold `llm.py`, `triage.py`, and `synthesize.py` contracts, CLI subcommands, and prompt templates (pair).
2. Implement and test `llm`, `triage`, and `synthesize` with `httpx.MockTransport`, network-guardrail tests, idempotent cache skipping, and raw-text fallback tests (delegate).
3. Calibrate prompts and timeouts against a real local LLM server on sample postings (pair).

## Phase 5: Company resolution and onboarding (deferred)

Given a company name, domain, or URL from a discovery hit (or manual input), locate the careers page, detect Greenhouse, Lever, or Ashby boards, check for matching postings, and draft a `companies.yaml` entry without silently modifying tracker files (optionally assisted by Phase 4 LLM integration when heuristics fall short).

## Phase 6: Additional ATS adapters (deferred)

Evaluate adding a Workday adapter or adopting an external scraper package if target portals outside Greenhouse, Lever, and Ashby require it.

## Open-source alternatives

Reference comparison for revisiting potential integrations as `job_hunt` evolves.

| package | overlap | where job_hunt differs |
| --- | --- | --- |
| `kalil0321/ats-scrapers` (Stapply) | Detects and normalizes Greenhouse, Lever, Ashby, Workday, and SmartRecruiters boards in Python. Top candidate to revisit if the watchlist expands past Greenhouse, Lever, and Ashby. | Synchronous `httpx` core with minimal dependencies vs. an async third-party scraper stack; includes tracking, cadence reporting, and triage. |
| `career-ops` (`career-ops-hq/career-ops`) | Local-first plaintext Markdown/YAML files, strict separation of engine and user data, and Greenhouse/Lever/Ashby scanning without auto-apply. | Standalone deterministic Python CLI with strict Pydantic YAML validation and weekly outreach cadence, vs. a Node.js + Playwright + AI coding-CLI harness focused on LLM scoring and tailored PDF resumes. |
| `python-jobspy` (`speedyapply/JobSpy`) | Python job scraping with normalized structured output. | Targets direct company ATS JSON endpoints instead of job aggregators (LinkedIn, Indeed, Glassdoor), avoiding anti-bot friction and heavy `pandas` dependencies. |
| `DaKheera47/job-ops`, `AienTech/dossier`, `uxdesignlab/job-search-terminal`, `shaileshpranav/Job-Tracker` | Local-first job tracking with optional local Ollama support (and Markdown mirroring in some). | Plaintext YAML/Markdown CLI with no database vs. Docker, web UI, and SQLite/Postgres apps focused on Kanban boards and CV generation. |
| `srbhr/Resume-Matcher` | Local-first privacy with Ollama support and deterministic parsing. | Company watchlist polling, outreach cadence, and living `profile.md` synthesis vs. PDF resume parsing and ATS keyword tailoring. |
| `manasmaheshwari/job-tracker`, `tfle/job-application-tracker` | Lightweight CLI or GitHub-based application stage tracking and funnel stats. | Adds ATS polling, strict YAML schemas, networking interaction logs, stale-lead nudges, and optional LLM triage. |
| `First2Apply` | Scheduled polling of ATS boards and job sites. | Git-diffable CLI and YAML workflow vs. an Electron desktop app built for rapid-apply alerts. |
