# Phase 2 Plan: Optional LLM Triage, Synthesis, and Multi-Mode Schema Fix

**Prime objective**: Close the full iterative job-search loop on top of Phase 1 (`fetch -> cache/postings.json -> triage against profile.md -> log -> synthesize profile.md updates`), starting with a quick schema fix so `work_mode` accepts multiple values (e.g. `[hybrid, remote]`) and unblocks live ATS testing.

**Current state**: Task 1 (`work_mode` multi-value sequence support) is committed (`e4ab140`) and live ATS smoke tests passed. `json-repair` is added to `pyproject.toml`. Task 2 scaffolds (`llm.py`, `triage.py`, `synthesize.py`, and CLI commands `triage`, `synthesize`) are ready for review.

**Next step**: Review and commit the Task 2 scaffold, then move to Task 3 (delegate) to implement and test `llm.py`, `triage.py`, `synthesize.py`, and CLI integration.

## Decisions

### Constantijn's calls
- Close the full iterative loop using the existing Greenhouse, Lever, and Ashby fetchers first (Option A) before adding new discovery sources such as Workday or `python-jobspy`.
- Allow `work_mode` to specify multiple options (such as `[hybrid, remote]`), not just a single value. Normalize `work_mode` on both `Company` and `Lead` to a sequence (a 1-element list for single values), and reject empty lists, duplicates, and combinations mixing `unknown` with concrete modes.
- Add `json-repair` to salvage slightly malformed JSON from smaller local models before falling back to raw text in `triage.py`.
- Keep triage and synthesis prompts next to the code that uses them (`triage.py` and `synthesize.py`) rather than in a separate `prompts.py`.
- On per-posting LLM failures during `triage`, record a `TriageError`, print a warning, and continue through remaining postings.
- Rely on prompt instructions plus `json-repair` for structured triage output (no `response_format` parameter yet).
- Have `jobhunt triage --limit N` cap the number of newly triaged postings per run.
- Keep this repository public and strictly free of personal data (`user_data/` stays gitignored and unread unless Constantijn explicitly grants a session exception).
- Ask before running each shell command when running in an un-sandboxed session.

### Approved proposals
- Reuse existing Phase 1 models (`LlmConfig`, `TriageResult`, `JobPosting`, `DataStore`, `validate_llm_host`), cache readers (`load_postings_cache`), CLI helpers (`_load_or_exit`, `_get_data_dir`), and offline test fixtures (`tests/conftest.py`, `httpx.MockTransport`) rather than creating parallel config or I/O layers.
- Start `llm.py` with raw `httpx` (`POST {base_url}/chat/completions`) instead of adding the `openai` Python SDK; revisit the SDK only if streaming or automatic retries are needed later.

## Agent handoff notes
- Read [AGENTS.md](../AGENTS.md) and [docs/ROADMAP.md](ROADMAP.md) before starting.
- Never inspect, edit, or commit files under `user_data/` unless Constantijn explicitly asks in that session. Always ask before each shell command in un-sandboxed sessions.
- All examples and test fixtures must stay fictional and Star Wars themed.
- After Task 1 fixes `work_mode`, run the live `validate` and `fetch --all-locations` smoke test on Constantijn's three test boards (with his approval) so he immediately gets real postings to work with.
- Before merging Phase 2, update [docs/ROADMAP.md](ROADMAP.md), record the ledger row via `python3 -I skills/workflow-checkin/session_stats.py ledger --plan /home/constantijn/repos/job_hunt/docs/PLAN.md --branch <branch>` from `~/repos/agentic_tools`, and delete this `docs/PLAN.md`.

## Reuse note

Searched `src/jobhunt/` and `tests/` for existing primitives to reuse across Phase 2:
- `src/jobhunt/models.py`: already defines `LlmConfig`, `TriageResult`, `JobPosting`, `Interaction`, `DataStore`, `validate_llm_host(llm, *, resolver=None)`, `load_datastore`, and `resolve_data_dir`.
- `src/jobhunt/filters.py`: already provides `load_postings_cache(cache_path)` for reading `<data-dir>/cache/postings.json`.
- `src/jobhunt/cli.py`: already provides `app`, `_get_data_dir`, `_load_or_exit`, `_format_validation_error`, `console`, and `err_console`.
- `tests/conftest.py`: already provides `examples_dir` and `examples_copy`; `tests/test_ats.py` and `tests/test_cli.py` establish the `httpx.MockTransport` offline testing pattern.
- New code needed: `src/jobhunt/llm.py`, `src/jobhunt/triage.py`, `src/jobhunt/synthesize.py`, two CLI subcommands (`triage`, `synthesize`), and multi-value `work_mode` handling in `src/jobhunt/models.py`.

## Phase 2 module contracts

- `models.py` (update): Accept either a single `WorkMode` string or a non-empty `list[WorkMode]` on `Company.work_mode` and `Lead.work_mode` (preserving backward compatibility with existing single-value YAML while supporting `[hybrid, remote]`).
- `llm.py`: OpenAI-compatible client calling `POST {base_url}/chat/completions`. Calls `validate_llm_host(config.llm)` before every request. Reads optional bearer token from `os.environ[api_key_env]` when `api_key_env` is non-empty (raises a clear error if the env var is unset; never reads keys from YAML). Accepts an optional `httpx.Client` for offline `httpx.MockTransport` tests.
- `triage.py`: Reads `<data-dir>/cache/postings.json` and `<data-dir>/profile.md`. Skips postings that already have a cached brief under `<data-dir>/cache/triage/<company_id>__<posting_id>.md` unless `--force` is set. Calls `llm.py`, repairs imperfect JSON via `json-repair` before validating into `TriageResult`, writes a clean Markdown brief (summary, green flags, red flags, unknowns, suggested interview questions), and falls back to saving the raw response in a Markdown brief if JSON parsing still fails.
- `synthesize.py`: Reads recent `interactions.yaml` entries (last `--weeks` ISO weeks) alongside `profile.md` and calls `llm.py` to print candidate updates to `profile.md` without modifying `profile.md` automatically.
- `cli.py` additions:
  - `jobhunt triage [--limit N] [--force]`
  - `jobhunt synthesize [--weeks 4]`

## Execution Tasks

- [x] Task 1: Support multi-value `work_mode` (single value or list such as `[hybrid, remote]`) in `models.py` and tests, then verify live `validate` and `fetch` against real ATS boards (pair)
- [ ] Task 2: Add `json-repair` to `pyproject.toml` and scaffold `llm.py`, `triage.py`, `synthesize.py`, prompt templates, and CLI subcommands (`triage`, `synthesize`) (pair)
- [ ] Task 3: Implement and test `llm.py`, `triage.py`, `synthesize.py`, and CLI integration with `httpx.MockTransport`, private-network guardrail tests, idempotent cache skipping, and `json-repair` + raw-text fallback (delegate)
- [ ] Task 4: Calibrate prompts and timeouts against a real local or opt-in LLM server on sample postings, update `README.md` and `docs/ROADMAP.md`, and run test/doc audits (pair)

## Verification

```bash
uv run pytest
uv run ruff check src tests
uv run jobhunt --data-dir examples validate
uv run jobhunt --data-dir examples status
```

Phase 2 unit tests will cover:
- `tests/test_models.py`: single-value and multi-value `work_mode` (`[hybrid, remote]`, empty list rejected, invalid value rejected).
- `tests/test_llm.py`: OpenAI-compatible request/response parsing, `api_key_env` resolution (including missing env var error), and pre-request rejection of public hosts when `allow_remote: false` via `httpx.MockTransport`.
- `tests/test_triage.py`: idempotent cache skipping and `--force` overwrite, `TriageResult` validation on valid JSON, `json-repair` salvage of fenced/trailing-comma JSON, raw-text fallback on non-JSON output, and `synthesize` prompt construction and non-destructive output.
