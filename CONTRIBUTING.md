# Contributing to envguard

Thank you for considering contributing to **envguard**! We welcome bug reports, feature requests, documentation improvements, and pull requests.

## Design Principles

1. **Zero runtime dependencies** — `envguard` must run using only the Python standard library (`dependencies = []` in `pyproject.toml`) across Python 3.9+.
2. **Safe by default** — Never print full secret values in diagnostics or logs; always mask sensitive strings.
3. **CI-friendly** — Preserve deterministic exit codes (`0` = pass, `1` = findings, `2` = usage/runtime error) and structured output (`text`, `json`, `github`).

## Local Development Setup

```bash
git clone https://github.com/ruibeauty/envguard.git
cd envguard

# Run the full unit test suite (no external test runner required)
PYTHONPATH=src python3 -m unittest discover -s tests -v

# Run envguard against the repository itself
PYTHONPATH=src python3 -m envguard scan . --strict
```

## Pull Request Checklist

- [ ] Code uses only the Python standard library and remains compatible with Python 3.9+.
- [ ] New features or bug fixes include unit tests under `tests/`.
- [ ] All tests pass (`PYTHONPATH=src python3 -m unittest discover -s tests -v`).
- [ ] Self-scan passes (`PYTHONPATH=src python3 -m envguard scan . --strict`).
- [ ] Documentation (`README.md` / `CHANGELOG.md`) is updated if user-facing behavior changed.

## Reporting Bugs & Requesting Features

Please use the GitHub Issue templates in `.github/ISSUE_TEMPLATE/` and include:
- Python version and OS
- Minimal redacted `.env` or schema snippet that reproduces the issue
- Expected vs. actual output
