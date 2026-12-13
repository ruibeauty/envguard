# envguard

[![CI](https://github.com/ruibeauty/envguard/actions/workflows/ci.yml/badge.svg)](https://github.com/ruibeauty/envguard/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/ruibeauty-envguard.svg)](https://pypi.org/project/ruibeauty-envguard/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)

**Zero-dependency Python CLI** for `.env` syntax linting, secret leak detection, `.env.example` synchronization & diffing, and JSON Schema validation.

`envguard` uses only the Python standard library (`dependencies = []`), starts up instantly, and integrates cleanly with local pre-commit workflows and CI/CD pipelines (including native GitHub Actions annotations, SARIF 2.1.0, and JSON output).

## Features

- **`.env` Syntax & Style Linting (`envguard lint`)** — Catches malformed assignments, invalid variable names, unclosed quotes, trailing garbage after quotes, duplicate keys, spaces around `=`, non-`UPPER_SNAKE_CASE` keys, unquoted spaces/shell metacharacters, empty values, trailing whitespace, unresolved `${VAR}` references, and optional alphabetical order checks.
- **Secret Leak Detection (`envguard scan`)** — Scans `.env` files or entire repositories for leaked credentials (AWS Access Keys, GitHub PATs, OpenAI & Anthropic API keys, Stripe live keys, Slack tokens/webhooks, Google API keys, PEM private keys, JWTs, embedded database URL passwords, and high-entropy secrets on sensitive keys) while skipping common placeholders and masking values in output.
- **`.env.example` Diff & Sync (`envguard diff`, `envguard sync`)** — Compares `.env` against `.env.example` to find missing/extra keys or unchanged placeholders, and automatically generates or updates `.env.example` while redacting secrets and preserving comments/safe defaults. Includes `--check` mode for CI.
- **JSON Schema Validation (`envguard validate`, `envguard init-schema`)** — Zero-dependency JSON Schema validator with `.env`-aware type coercion (`string`, `integer`, `number`, `boolean`, `array`, `object`, `null`), `required`, `dependentRequired`, `additionalProperties`, `enum`, `const`, `pattern`, numeric/length/array bounds, `allOf`/`anyOf`/`oneOf`/`not`, and `format` checks (`uri`, `email`, `ipv4`, `ipv6`, `uuid`, `hostname`, `date`, `date-time`, `port`).
- **All-in-One Check (`envguard check`)** — Runs lint, secret scan, and auto-detected `.env.example` diff & `env.schema.json` validation in one command.
- **CI-Ready Output** — Supports `--format text`, `--format json`, `--format github` (`::error` / `::warning` annotations), and `--format sarif` (SARIF 2.1.0 for GitHub Code Scanning).

## Installation

Requires Python 3.10+ with **no third-party dependencies**.

```bash
pip install ruibeauty-envguard
```

Once installed, invoke the CLI directly via `envguard`:

```bash
envguard --version
```

Or install from source:

```bash
git clone https://github.com/ruibeauty/envguard.git
cd envguard
pip install .
```

Or run directly without installing:

```bash
PYTHONPATH=src python3 -m envguard --help
```

## Quick Start

### 1. Lint `.env` files

```bash
envguard lint .env .env.example
envguard lint .env --strict --check-order
envguard lint .env --ignore EG009,EG010 --format json
```

### 2. Scan for leaked secrets

```bash
# Scan a single .env.example or an entire repository
envguard scan .env.example
envguard scan . --strict --format github
```

Add `# envguard:ignore` on a line to suppress an intentional false positive.

### 3. Diff and sync `.env.example`

```bash
# Compare .env with .env.example
envguard diff .env .env.example --check-placeholders

# Preview synchronized .env.example
envguard sync .env .env.example

# Write updates (preserving existing comments & entries, pruning removed keys)
envguard sync .env .env.example --write --prune

# Verify in CI that .env.example is up to date
envguard sync .env .env.example --check
```

### 4. Validate `.env` with JSON Schema

Generate a starter schema from an existing `.env` or `.env.example`:

```bash
envguard init-schema .env.example -o env.schema.json
```

Validate `.env` against `env.schema.json`:

```bash
envguard validate .env env.schema.json
envguard validate .env env.schema.json --include-os-env --format json
```

Example `env.schema.json`:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "App Environment",
  "type": "object",
  "additionalProperties": false,
  "required": ["APP_ENV", "PORT", "DATABASE_URL"],
  "properties": {
    "APP_ENV": {
      "type": "string",
      "enum": ["development", "staging", "production"]
    },
    "PORT": {
      "type": "integer",
      "minimum": 1,
      "maximum": 65535
    },
    "DEBUG": {
      "type": "boolean"
    },
    "DATABASE_URL": {
      "type": "string",
      "format": "uri"
    },
    "ALLOWED_HOSTS": {
      "type": "array",
      "minItems": 1,
      "items": { "type": "string", "format": "hostname" }
    }
  }
}
```

### 5. Run all checks together

```bash
envguard check .env
envguard check .env --example .env.example --schema env.schema.json --strict
```

## Configuration (`.envguard.toml` or `pyproject.toml`)

`envguard` automatically discovers `.envguard.toml` or `[tool.envguard]` in `pyproject.toml` by walking upward from the current directory (override with `--config <path>` or disable with `--no-config`):

```toml
# .envguard.toml
strict = true
check_order = false
format = "text"
ignore = ["EG009", "EG010"]
exclude = ["fixtures", "vendor"]
entropy_threshold = 3.5
min_length = 16
example = ".env.example"
schema = "env.schema.json"
```

## Using with `pre-commit`

Add `envguard` to your `.pre-commit-config.yaml`:

```yaml
repos:
  - repo: https://github.com/ruibeauty/envguard
    rev: v0.3.0
    hooks:
      - id: envguard-lint
      - id: envguard-scan
      - id: envguard-sync-check
```

## Using as a GitHub Action (with SARIF Code Scanning)

Run `envguard` directly in any GitHub Actions workflow — no installation step required:

```yaml
- name: Scan repository for leaked secrets (SARIF)
  uses: ruibeauty/envguard@v0.3.0
  with:
    command: scan
    args: ". --strict"
    sarif-file: results/envguard.sarif

- name: Upload SARIF to GitHub Code Scanning
  if: always()
  uses: github/codeql-action/upload-sarif@v3
  with:
    sarif_file: results/envguard.sarif
```

See the [`examples/`](examples/) directory for complete starter templates (`.env.example`, `env.schema.json`, `.envguard.toml`, and a full Code Scanning workflow).

## Rule Codes

| Range | Category | Examples |
| :--- | :--- | :--- |
| `EG001`–`EG012` | Syntax & Linting | Missing `=`, invalid key, unclosed quote, duplicate key, spaces around `=`, casing, unquoted special chars, unresolved `${VAR}`, ordering |
| `EG101`–`EG115` | Secret Detection | AWS, GitHub, GitLab, OpenAI, Anthropic, Stripe, Slack, Google, PyPI, npm, SendGrid, PEM private keys, JWT, embedded DB URL passwords, high-entropy sensitive keys |
| `EG201`–`EG204` | Diff & Sync | Missing key in `.env`, extra key in `.env`, unchanged template placeholder, `.env.example` out of date |
| `EG301`–`EG312` | JSON Schema | Missing required key, type mismatch, `const`/`enum`, length/pattern/range/array constraints, `format`, `dependentRequired`, `additionalProperties` |

## Exit Codes

- `0` — All checks passed
- `1` — Validation, lint, diff, or secret findings detected
- `2` — Usage, file-not-found, or invalid schema/config error

## Development

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m envguard scan . --strict
```

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md) for guidelines.

## License

[MIT](LICENSE) © 2026 Rui Yang
