# Repository instructions

This repository is public. Keep all code, tests, examples, and documentation free of personal information.

## Privacy boundary
- Never commit, read, or modify personal files under `user_data/` (gitignored), resumes, contact names, private rubrics, API keys, or private LAN IP addresses.
- Develop and test strictly against fictional Star Wars themed data under `examples/` and offline fixtures in `tests/`.
- User data defaults to gitignored `user_data/` and can be overridden at runtime via `--data-dir` or `JOBHUNT_DATA_DIR`.

## Commands
- Run tests: `uv run pytest`
- Run linter: `uv run ruff check src tests`
- Run CLI on sample data: `uv run jobhunt --data-dir examples validate` and `uv run jobhunt --data-dir examples status`

## Design constraints
- Keep runtime dependencies minimal and battle-tested: `pyyaml`, `pydantic` (v2), `httpx`, and `beautifulsoup4` (using stdlib `html.parser` backend), plus Python stdlib (`json`, `ipaddress`, `argparse`). Defer heavy browser/aggregator scraping frameworks (`playwright`, `python-jobspy`) unless non-ATS portals require them later.
- Keep deterministic fetching, parsing, filtering, and reporting usable with no LLM configured.
- Enforce `allow_remote: false` by default in the LLM client (permitting loopback and private LAN addresses only unless the user opts in explicitly).
