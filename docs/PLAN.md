# Job Hunt CLI Implementation Plan

**Prime objective**: Build a lightweight, plaintext-first Python CLI (`jobhunt`) for tracking a targeted job search: validating YAML trackers with Pydantic, polling public ATS job boards (Greenhouse, Lever, Ashby), filtering and caching structured postings, reporting weekly outreach/application cadence, and optionally running an OpenAI-compatible LLM (local/LAN by default, or opt-in hosted API) to triage cached postings and synthesize notes.

**Current state**: Phase 1 complete (Tasks 1 through 4: `pyproject.toml`, `examples/`, `src/jobhunt/` Phase 1 CLI, offline tests, and `README.md`). Ready to record the ledger row, handle durable notes / delete `PLAN.md`, and merge the Phase 1 PR.

**Next step**: Review and commit `README.md`, decide which durable notes (such as the OSS alternatives table or Phase 2 outline) to keep in `docs/` before deleting `PLAN.md`, record the ledger row, and merge Phase 1 to `main`.

## Decisions

### Constantijn's calls
- Keep this repository public and strictly free of personal data (no personal names, resumes, private IPs, contacts, or private rubrics). Personal files live in gitignored `user_data/` (never read or modified by coding agents) or an external directory passed via `--data-dir` or `JOBHUNT_DATA_DIR`.
- Use Star Wars themed fictional data for all `examples/` files and sample fixtures so example data stays fun and completely uncorrelated to real users.
- Use plaintext files (Markdown + YAML, via `ruamel.yaml` for comment-preserving writes) rather than SQLite so data stays portable, human-editable, and cleanly git-diffable.
- Use `pydantic` (v2) for data models and validation, `typer` (with bundled `rich`) for the type-annotated CLI and terminal formatting, and `markdownify` on top of `beautifulsoup4` for HTML job descriptions.
- Defer Phase 2 dependency decisions (`json-repair`, `openai` Python SDK) until Task 5.
- Keep fixed location tier fields (`preferred`, `secondary`, `exceptional`, `exclude`) on `LocationRules` for now.
- Default unset optional fields on `Interaction` (`company_id`, `lead_id`, `person`, `rubric_signal`) to `None` and omit `None` keys when writing YAML.
- Measure lead staleness across active stages (`new`, `researching`, `applied`, `interviewing`, `offer`) from `max(lead.added, latest interaction date for that lead)`.
- Keep `Company.sector` as free text for now (not a `Literal` enum), and use explicit headcount bands (`"<50"`, `"50-200"`, `"200-1000"`, `"1000+"`) for `CompanySize`.
- Make deterministic fetching, parsing, filtering, and cadence reporting the standalone core; keep LLM integration strictly optional so users can read structured outputs directly or attach either a local model (such as Ollama on localhost or a private LAN host) or an opt-in hosted/subscription OpenAI-compatible API.
- Task collaboration modes: `pair` for schemas, contracts, prompts, and workflow docs; `delegate` for implementation and unit tests.

### Approved proposals
- **Dependencies**: Use `uv` with Python >=3.12, `ruamel.yaml`, `pydantic` (v2), `httpx`, `beautifulsoup4` (pure-Python `html.parser` backend), `markdownify`, and `typer` (which bundles `rich`) at runtime, Python stdlib (`json`, `ipaddress`, `socket`, `tempfile`) for utilities, and `pytest`/`ruff` for development. Defer Phase 2 options (`json-repair` for malformed local-LLM JSON; `openai` SDK with a custom `httpx.Client` preserving the `allow_remote: false` guardrail) until Task 5, and defer heavy scraping frameworks (`playwright`, `python-jobspy`, `scrapy`, `ats-scrapers`) unless watchlist portals outside Greenhouse/Lever/Ashby require them later.
- **Strict schema validation**: Configure Pydantic models with `ConfigDict(extra="forbid")` so typos in hand-edited YAML keys fail fast with clear error messages.
- **Zero personal defaults in code**: Targets (`weekly_target`, `stale_days`), location tiers, title keyword rules, and optional `llm:` settings live in `<data-dir>/config.yaml`.
- **Read-only `fetch` on `leads.yaml`**: Polling ATS boards writes normalized postings (including plain-text descriptions) to `<data-dir>/cache/postings.json` and prints a filtered summary without mutating `leads.yaml`.
- **Private-network-by-default LLM guardrail**: `llm.py` speaks standard OpenAI-compatible `POST {base_url}/chat/completions`. When `allow_remote` is `false` (default), `base_url` must resolve to loopback (`localhost`, `127.0.0.1`, `::1`) or a private RFC 1918/ULA LAN address (`ipaddress.ip_address(...).is_private`), preventing accidental data leaks to public endpoints. Opt-in remote/subscription APIs require `allow_remote: true` and read credentials from an environment variable (`api_key_env`), never from YAML.

## Agent handoff notes
- This file is the single handoff and resume document for a fresh session; delete it before merging the final PR (and record the ledger row per personal planning rules).
- Never run global tool installers (`uv tool install`, `pipx`, etc.); run commands project-locally with `uv run ...`.
- Never inspect or edit gitignored `user_data/`; test strictly against `examples/` and offline `tests/` fixtures.
- Keep all `examples/` data and test fixtures Star Wars themed (for example Coruscant, Naboo, Cloud City, Incom Corporation, Kuat Drive Yards, Mon Calamari Shipyards).

## Architecture

**Reuse note**: Fresh repository; no existing code to reuse. All modules under `src/jobhunt/`, `tests/`, and `examples/` are new.

```mermaid
flowchart LR
    subgraph Data["User data directory (--data-dir / JOBHUNT_DATA_DIR / gitignored user_data/)"]
        P["profile.md\n(living criteria & flags)"]
        CFG["config.yaml\n(targets, filters, optional llm)"]
        C["companies.yaml\n(watchlist + ATS boards)"]
        L["leads.yaml\n(active pipeline)"]
        I["interactions.yaml\n(weekly activity log)"]
        CACHE["cache/ (gitignored)\npostings.json & triage/*.md"]
    end

    C -->|"jobhunt fetch"| CACHE
    CFG -->|"filter rules"| CACHE
    L -->|"dedup"| CACHE
    I -->|"jobhunt status"| R["Cadence & pipeline report"]
    CACHE -->|"jobhunt triage (optional)"| LLM["OpenAI-compatible LLM\n(local/LAN by default)"]
    P -->|"rubric context"| LLM
    LLM -->|"Markdown briefs"| CACHE
    I -->|"jobhunt synthesize (optional)"| LLM
```

## Data directory layout (`--data-dir`, default `$JOBHUNT_DATA_DIR` or `./user_data`)

Personal data lives in gitignored `user_data/` or an external directory (mirrored by a Star Wars toy dataset in `examples/`).

### `config.yaml`
```yaml
weekly_target: 3
stale_days: 14

locations:
  preferred: ["coruscant", "galactic city"]
  secondary: ["naboo", "theed", "corellia"]
  exceptional: ["cloud city", "bespin"]
  exclude: ["tatooine", "mustafar"]

title_keywords:
  include: ["engineer", "systems", "operations", "logistics", "navigation", "fleet"]
  exclude: ["padawan", "intern", "internship", "sales", "recruiter"]

# Optional (Phase 2). Omit entirely to use deterministic CLI features only.
# llm:
#   base_url: "http://127.0.0.1:11434/v1"
#   model: "qwen2.5:14b"
#   timeout_seconds: 180
#   allow_remote: false
#   api_key_env: ""   # Optional env var name for hosted/authenticated endpoints
```

### `companies.yaml`
```yaml
companies:
  - id: incom-corp
    name: Incom Corporation
    sector: aerospace        # Freeform text
    size: "50-200"           # "<50" | "50-200" | "200-1000" | "1000+"
    locations: [Coruscant, Corellia]
    work_mode: in-person     # in-person | hybrid | remote | unknown
    priority: high           # high | medium | watch
    careers_url: https://incom.example/careers
    ats:                     # Optional; only added for verified public boards
      provider: greenhouse   # greenhouse | lever | ashby
      board: incom-corp
    why: Well-maintained starfighter tooling and strong field-service documentation.
    flags: ""
    contacts: []
```

### `leads.yaml`
```yaml
leads:
  - id: incom-fleet-ops-2026
    company_id: incom-corp
    title: Senior Starship Operations Engineer
    url: https://incom.example/jobs/t65
    location: Coruscant
    work_mode: in-person
    stage: researching       # new | researching | applied | interviewing | offer | passed | rejected | withdrawn
    resume: general          # Freeform label matching user's resume variants
    source: ats              # ats | referral | direct | outreach | board
    added: "2026-12-13"
    fit_summary: ""
    next_action: ""
```

### `interactions.yaml`
```yaml
interactions:
  - date: "2026-12-13"
    kind: coffee-chat        # submission | call | coffee-chat | interview | outreach | follow-up
    company_id: incom-corp
    lead_id: incom-fleet-ops-2026
    person: Wedge Antilles
    summary: Discussed hangar testing workflows and team size.
    rubric_signal: Strong green flag on practical testing loops and open postmortems.
```

### `profile.md`
Freeform Markdown holding the user's living criteria (priorities, green flags, red flags, interview questions, framing notes). Used directly by humans and passed as context to Phase 2 LLM prompts.

## Package design (`src/jobhunt/`)

### Phase 1: Core deterministic CLI
- `models.py`: Pydantic v2 models (`Config`, `LocationRules`, `KeywordRules`, `LlmConfig`, `AtsConfig`, `Company`, `Lead`, `Interaction`, `JobPosting`, `TriageResult`) with `ConfigDict(extra="forbid")`, `Literal` enums, `datetime.date` fields, `PositiveInt` targets, `ruamel.yaml` round-trip YAML load/dump helpers (preserving comments and formatting on writes), and cross-file dataset validation (`DataStore` checking unique IDs, valid `company_id`/`lead_id` references, and `LlmConfig` host policy).
- `ats.py`: Public JSON board fetchers using `httpx` with explicit timeouts and isolated per-company error handling:
  - Greenhouse: `GET https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true` (convert HTML `content` to clean Markdown via `beautifulsoup4` + `markdownify`)
  - Lever: `GET https://api.lever.co/v0/postings/{board}?mode=json` (`descriptionPlain` + `lists`)
  - Ashby: `GET https://api.ashbyhq.com/posting-api/job-board/{board}` (`descriptionPlain` with `beautifulsoup4` + `markdownify` HTML fallback)
  - Normalizes into `JobPosting(company_id, posting_id, title, location, url, department, updated_at, fetched_at, description)`. Accepts an optional `httpx.Client` (tested offline with `httpx.MockTransport`).
- `filters.py`: Classifies location tiers dynamically from `config.yaml` (preserving configured tier order while respecting `exclude`), applies title include/exclude keywords, deduplicates against URLs or `(company_id, title)` in `leads.yaml`, and writes matched postings to `<data-dir>/cache/postings.json` via Pydantic JSON serialization.
- `reporting.py`: Groups `interactions.yaml` by ISO week (Monday to Sunday) against `config.weekly_target` with breakdown by `kind`; lists active leads by stage; flags leads missing `next_action` or untouched for >`config.stale_days`; lists `high`-priority companies with zero leads or interactions.
- `cli.py`: `typer` CLI (with bundled `rich` tables/output) exposing global `--data-dir PATH` (default `$JOBHUNT_DATA_DIR` or `user_data`), subcommands:
  - `validate`: validate all YAML files and cross-references.
  - `fetch [--company ID] [--all-locations] [--no-cache] [--format table|json]`: poll ATS boards, filter, cache to `cache/postings.json`, and print matched unlogged postings.
  - `status [--weeks 4]`: print weekly cadence, active leads, stale-lead nudges, and untouched high-priority companies.
  - `log --kind KIND --summary TEXT [--company ID] [--lead ID] [--person NAME] [--date YYYY-MM-DD] [--signal TEXT]`: append a validated entry to `interactions.yaml`.

### Phase 2: Optional LLM integration
- `llm.py`: `httpx` client calling `POST {base_url}/chat/completions` (or revisit using the `openai` Python SDK with a custom `httpx.Client` at Task 5). Enforces loopback/private-LAN host check via `socket.getaddrinfo` + `ipaddress` before issuing any request unless `allow_remote: true`. Optionally attaches `Authorization: Bearer <env>` when `api_key_env` is set. Accepts an optional `httpx.Client` for offline `httpx.MockTransport` tests.
- `triage.py`: Reads `<data-dir>/cache/postings.json` and `<data-dir>/profile.md`. For each posting not yet cached in `<data-dir>/cache/triage/`, calls the configured LLM to produce a `TriageResult` and writes a structured Markdown brief (matched green/red flags, unknowns to probe + suggested interview questions, concise summary). Handles imperfect JSON from smaller local models with a clean raw-text fallback (revisit adding `json-repair` at Task 5).
- `synthesize.py`: Reads recent `interactions.yaml` entries alongside `profile.md` and drafts candidate updates to `profile.md` without auto-editing it.
- CLI additions:
  - `triage [--limit N] [--force]`
  - `synthesize [--weeks 4]`

## Execution Tasks

### Phase 1: Core CLI
- [x] Task 1: Set up `pyproject.toml` (`ruamel.yaml`, `pydantic`, `httpx`, `beautifulsoup4`, `markdownify`, `typer`), `.gitignore` (including `user_data/` and `examples/cache/`), and Star Wars themed `examples/` dataset (pair)
- [x] Task 2: Scaffold `src/jobhunt/` Phase 1 Pydantic models (including `JobPosting.description` and optional `LlmConfig`), validators, ATS fetchers, filters, reporting, and CLI interface (pair)
- [x] Task 3: Implement and test Phase 1 (`models`, `ats`, `filters`, `reporting`, `cli`) with `httpx.MockTransport` offline unit tests and `examples/` checks (delegate)
- [x] Task 4: Write `README.md` (purpose, `uv` setup, `--data-dir` / `user_data/` usage, optional LLM setup) and run end-to-end Phase 1 verification (pair)

### Phase 2: Optional LLM integration
- [ ] Task 5: Scaffold `src/jobhunt/llm.py` (`httpx` OpenAI-compatible client with private-network default guardrail), `triage.py`, and `synthesize.py` contracts and prompt templates (pair)
- [ ] Task 6: Implement and test `llm`, `triage`, and `synthesize` with `httpx.MockTransport`, network-guardrail tests, and idempotent cache handling (delegate)
- [ ] Task 7: Calibrate prompts and timeouts against a real local LLM server on sample postings (pair)

### Phase 3 (deferred, only if needed)
- Evaluate adding a Workday adapter or optional scraping extra (`playwright`, `python-jobspy`) if target portals outside Greenhouse/Lever/Ashby require it.

## Verification

```bash
uv run pytest
uv run ruff check src tests
uv run jobhunt --data-dir examples validate
uv run jobhunt --data-dir examples status
```

Unit tests cover:
- `tests/test_models.py`: Pydantic schema validation, unknown-key rejection (`extra="forbid"`), enums, ISO dates, broken foreign keys, `LlmConfig` private-network vs. remote checks, round-trip `log` writes.
- `tests/test_ats.py`: Greenhouse (including HTML stripping), Lever, and Ashby payload normalization and isolated per-board failures using offline Star Wars fixtures.
- `tests/test_filters.py`: location tiering, keyword include/exclude rules, lead deduplication, and `cache/postings.json` serialization.
- `tests/test_reporting.py`: ISO week bucketing, configurable `weekly_target`, stale-lead detection, and untouched high-priority companies.
- `tests/test_llm.py` (Phase 2): OpenAI-compatible request/response handling, `api_key_env` resolution, and rejection of public hosts when `allow_remote: false` (while permitting `localhost`, `127.0.0.1`, `::1`, and RFC 1918 private LAN IPs).
- `tests/test_triage.py` (Phase 2): idempotent skipping of cached briefs, `TriageResult` JSON parsing, raw-text fallback, and synthesis prompt building using mocked responses.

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
