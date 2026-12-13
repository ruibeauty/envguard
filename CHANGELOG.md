# Changelog

All notable changes to **envguard** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.3.0] - 2026-12-13

### Added
- **SARIF 2.1.0 output format** (`--format sarif` and `format = "sarif"` in `.envguard.toml`), enabling native upload to GitHub Code Scanning / Security tab.
- **Reusable Composite GitHub Action** (`action.yml`) supporting `uses: ruibeauty/envguard@v0.3.0` with `command`, `args`, `format`, `sarif-file`, `python-version`, and `working-directory` inputs.
- **Ready-to-use `examples/` directory** featuring `.env.example`, `env.schema.json`, `.envguard.toml`, and a GitHub Code Scanning workflow template.
- **CI action smoke-test job** verifying `action.yml`, SARIF output generation, and `examples/` validation on every PR.

## [0.2.0] - 2026-12-13

### Added
- **Project configuration support** (`.envguard.toml` and `pyproject.toml` `[tool.envguard]`) with upward auto-discovery, `--config`, and `--no-config` flags, remaining 100% zero-dependency across Python 3.9–3.13.
- **Pre-commit framework integration** via `.pre-commit-hooks.yaml` (`envguard-lint`, `envguard-scan`, `envguard-diff`, `envguard-sync-check`).
- **Additional secret leak patterns**: GitLab PAT (`EG112`), PyPI API token (`EG113`), npm access token (`EG114`), and SendGrid API key (`EG115`).
- **Community & release infrastructure**: `CONTRIBUTING.md`, `SECURITY.md`, `CHANGELOG.md`, GitHub Issue/PR templates, and a PyPI Trusted Publishing release workflow (`.github/workflows/release.yml`).

## [0.1.0] - 2026-12-13

### Added
- Initial zero-dependency release of `envguard`.
- `.env` parser and linter (`EG001`–`EG012`).
- Secret leak detector (`EG101`–`EG111`) with Shannon entropy analysis and output masking.
- `.env` vs `.env.example` diff and sync commands (`EG201`–`EG204`).
- Zero-dependency JSON Schema validator and starter schema generator (`EG301`–`EG312`).
- `text`, `json`, and `github` Actions output formatters.
