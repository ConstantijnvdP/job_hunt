# job_hunt

`jobhunt` is a plaintext-first Python CLI for running a targeted job search. It validates hand-edited YAML tracker files, polls public ATS job boards (Greenhouse, Lever, and Ashby), filters and caches matching postings without modifying your pipeline, and reports weekly outreach cadence and stale leads.

All core features are deterministic and require no LLM.

## Setup

Requires Python 3.12 or newer and [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync
```

## Data directory and privacy

`jobhunt` reads and writes tracker files inside a data directory resolved in this order:

1. `--data-dir PATH` on the command line
2. `JOBHUNT_DATA_DIR` environment variable
3. `./user_data` (default, gitignored)

Keep personal files inside `user_data/` or a separate directory outside this repository. A fictional Star Wars dataset in `examples/` shows the expected layout (`config.yaml`, `companies.yaml`, `leads.yaml`, `interactions.yaml`, and `profile.md`). Copy it as a starting point:

```bash
cp -r examples user_data
```

Cached postings are written to `<data-dir>/cache/postings.json`, which is gitignored for both `user_data/` and `examples/`.

## Usage

Try the CLI on the sample dataset first:

```bash
uv run jobhunt --data-dir examples validate
uv run jobhunt --data-dir examples status
```

Available commands:

- `jobhunt validate`: Check YAML syntax, strict schemas (unknown keys fail fast), cross-file references, and optional LLM host policy.
- `jobhunt fetch [--company ID] [--all-locations] [--no-cache] [--format table|json]`: Poll configured Greenhouse, Lever, and Ashby boards, filter by title keywords and location tiers, deduplicate against `leads.yaml`, cache matched postings to `cache/postings.json`, and print a summary without editing `leads.yaml`.
- `jobhunt status [--weeks 4]`: Report ISO-week interaction cadence against `weekly_target`, active leads by stage, leads missing `next_action` or untouched past `stale_days`, and untouched high-priority companies.
- `jobhunt log --kind KIND --summary TEXT [--company ID] [--lead ID] [--person NAME] [--date YYYY-MM-DD] [--signal TEXT]`: Append a validated interaction to `interactions.yaml` while preserving existing YAML comments and formatting.

## Optional LLM configuration

No LLM is required for any command above. When you want to prepare `config.yaml` for local or remote OpenAI-compatible triage (planned for Phase 2), add an `llm` block (see `examples/config.yaml` for the commented template):

- By default, `allow_remote` is `false`: `base_url` must resolve to loopback (`localhost`, `127.0.0.1`, `::1`) or a private RFC 1918 / ULA LAN address. Public, link-local, and unspecified addresses fail validation.
- To opt in to a hosted OpenAI-compatible API, set `allow_remote: true` and provide the credential via an environment variable named in `api_key_env` rather than putting keys in YAML.

## Development

```bash
uv run pytest
uv run ruff check src tests
```
