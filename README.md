# envguard

[![CI](https://github.com/ruibeauty/envguard/actions/workflows/ci.yml/badge.svg)](https://github.com/ruibeauty/envguard/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/)

**Zero-dependency Python CLI** for `.env` syntax linting, secret leak detection, `.env.example` synchronization & diffing, and JSON Schema validation.

`envguard` uses only the Python standard library (`dependencies = []`), starts up instantly, and integrates cleanly with local pre-commit workflows and CI/CD pipelines (including native GitHub Actions annotations and JSON output).

## Features

- **`.env` Syntax & Style Linting (`envguard lint`)** — Catches malformed assignments, invalid variable names, unclosed quotes, trailing garbage after quotes, duplicate keys, spaces around `=`, non-`UPPER_SNAKE_CASE` keys, unquoted spaces/shell metacharacters, empty values, trailing whitespace, unresolved `${VAR}` references, and optional alphabetical order checks.
- **Secret Leak Detection (`envguard scan`)** — Scans `.env` files or entire repositories for leaked credentials (AWS Access Keys, GitHub PATs, OpenAI & Anthropic API keys, Stripe live keys, Slack tokens/webhooks, Google API keys, PEM private keys, JWTs, embedded database URL passwords, and high-entropy secrets on sensitive keys) while skipping common placeholders and masking values in output.
- **`.env.example` Diff & Sync (`envguard diff`, `envguard sync`)** — Compares `.env` against `.env.example` to find missing/extra keys or unchanged placeholders, and automatically generates or updates `.env.example` while redacting secrets and preserving comments/safe defaults. Includes `--check` mode for CI.
- **JSON Schema Validation (`envguard validate`, `envguard init-schema`)** — Zero-dependency JSON Schema validator with `.env`-aware type coercion (`string`, `integer`, `number`, `boolean`, `array`, `object`, `null`), `required`, `dependentRequired`, `additionalProperties`, `enum`, `const`, `pattern`, numeric/length/array bounds, `allOf`/`anyOf`/`oneOf`/`not`, and `format` checks (`uri`, `email`, `ipv4`, `ipv6`, `uuid`, `hostname`, `date`, `date-time`, `port`).
- **All-in-One Check (`envguard check`)** — Runs lint, secret scan, and auto-detected `.env.example` diff & `env.schema.json` validation in one command.
- **CI-Ready Output** — Supports `--format text`, `--format json`, and `--format github` (`::error` / `::warning` annotations).

## Installation

Requires Python 3.9+ with **no third-party dependencies**.

```bash
# Install from source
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

## Rule Codes

| Range | Category | Examples |
| :--- | :--- | :--- |
| `EG001`–`EG012` | Syntax & Linting | Missing `=`, invalid key, unclosed quote, duplicate key, spaces around `=`, casing, unquoted special chars, unresolved `${VAR}`, ordering |
| `EG101`–`EG111` | Secret Detection | AWS, GitHub, OpenAI, Anthropic, Stripe, Slack, Google, PEM private keys, JWT, embedded DB URL passwords, high-entropy sensitive keys |
| `EG201`–`EG204` | Diff & Sync | Missing key in `.env`, extra key in `.env`, unchanged template placeholder, `.env.example` out of date |
| `EG301`–`EG312` | JSON Schema | Missing required key, type mismatch, `const`/`enum`, length/pattern/range/array constraints, `format`, `dependentRequired`, `additionalProperties` |

## Exit Codes

- `0` — All checks passed
- `1` — Validation, lint, diff, or secret findings detected
- `2` — Usage, file-not-found, or invalid schema error

## Development

```bash
python3 -m unittest discover -s tests -v
```

## License

[MIT](LICENSE) © 2026 Rui Yang
