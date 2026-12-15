# Roadmap and Phase 2 handoff

Phase 1 is complete (see [README.md](../README.md) for current commands and privacy defaults). Start Phase 2 on a new branch with its own execution plan.

## Phase 2: Optional LLM integration

Phase 2 adds optional triage and note synthesis on top of `<data-dir>/cache/postings.json`, `<data-dir>/interactions.yaml`, and `<data-dir>/profile.md`, while keeping all Phase 1 commands usable without an LLM.

### Planned components

- **LLM client (`llm.py`)**: Speaks OpenAI-compatible `POST {base_url}/chat/completions`, calls `validate_llm_host` from [models.py](../src/jobhunt/models.py) before every request, reads credentials only from the env var named in `api_key_env`, and accepts an injectable `httpx.Client` for offline `httpx.MockTransport` tests.
- **Posting triage (`triage.py`)**: Reads `<data-dir>/cache/postings.json` and `<data-dir>/profile.md`. For each posting not yet cached under `<data-dir>/cache/triage/`, calls the configured LLM to produce a `TriageResult` (defined in [models.py](../src/jobhunt/models.py)) and writes a Markdown brief with a clean raw-text fallback when smaller local models emit imperfect JSON.
- **Profile synthesis (`synthesize.py`)**: Reads recent `interactions.yaml` entries alongside `profile.md` and drafts candidate updates to `profile.md` without editing it automatically.
- **CLI additions**: `jobhunt triage` (with `--limit` and `--force`) and `jobhunt synthesize` (with `--weeks`).

### Deferred dependency decisions to revisit at Phase 2 start

- **`openai` Python SDK vs. raw `httpx`**: Revisit whether to keep raw `httpx` or adopt the official `openai` SDK (configured with a custom `httpx.Client` that still enforces `validate_llm_host`) for retries and backoff.
- **`json-repair`**: Revisit adding `json-repair` to salvage slightly malformed JSON from smaller local models (code fences, trailing commas) before falling back to raw text in `triage.py`.

### Planned Phase 2 sequence

1. Scaffold `llm.py`, `triage.py`, and `synthesize.py` contracts, CLI subcommands, and prompt templates (pair).
2. Implement and test `llm`, `triage`, and `synthesize` with `httpx.MockTransport`, network-guardrail tests, idempotent cache skipping, and raw-text fallback tests (delegate).
3. Calibrate prompts and timeouts against a real local LLM server on sample postings (pair).

## Phase 3: Deferred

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
