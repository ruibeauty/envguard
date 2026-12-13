"""Command-line interface for envguard."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from typing import List, Optional, Sequence

from envguard import __version__
from envguard.config import EnvGuardConfig, discover_config, load_config_file
from envguard.diff import diff_env, sync_example_text
from envguard.formatter import (
    count_severities,
    format_issues_github,
    format_issues_json,
    format_issues_sarif,
    format_issues_text,
    should_use_color,
)
from envguard.linter import lint_env
from envguard.parser import Issue, parse_env_file
from envguard.schema import generate_schema_from_env, load_schema, validate_env_against_schema
from envguard.secrets import scan_paths


def _parse_ignore(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    return [item.strip().upper() for item in raw.split(",") if item.strip()]


def _load_effective_config(args: argparse.Namespace) -> EnvGuardConfig:
    if getattr(args, "no_config", False):
        return EnvGuardConfig()
    config_path = getattr(args, "config", None)
    if config_path:
        return load_config_file(config_path)
    cfg, _ = discover_config()
    return cfg


def _resolve_format(args: argparse.Namespace, cfg: EnvGuardConfig) -> str:
    if getattr(args, "format", None) is not None:
        return str(args.format)
    if cfg.format is not None:
        return cfg.format
    return "text"


def _resolve_ignore(args: argparse.Namespace, cfg: EnvGuardConfig) -> List[str]:
    merged: List[str] = list(cfg.ignore)
    for code in _parse_ignore(getattr(args, "ignore", None)):
        if code not in merged:
            merged.append(code)
    return merged


def _resolve_bool(cli_flag: bool, cfg_value: Optional[bool]) -> bool:
    if cli_flag:
        return True
    return bool(cfg_value) if cfg_value is not None else False


def _emit_issues(
    issues: Sequence[Issue],
    *,
    command: str,
    fmt: str,
    no_color: bool,
    strict: bool = False,
    success_message: str = "All checks passed.",
    extra_json: Optional[dict[str, object]] = None,
) -> int:
    errors, warnings = count_severities(issues)
    failed = errors > 0 or (strict and warnings > 0)

    if fmt == "json":
        print(format_issues_json(issues, command=command, ok=not failed, extra=extra_json))
    elif fmt == "github":
        output = format_issues_github(issues)
        if output:
            print(output)
    elif fmt == "sarif":
        print(format_issues_sarif(issues, tool_version=__version__))
    else:
        print(
            format_issues_text(
                issues,
                use_color=should_use_color(no_color),
                success_message=success_message,
            )
        )
    return 1 if failed else 0


def _cmd_lint(args: argparse.Namespace, cfg: EnvGuardConfig) -> int:
    ignore_codes = _resolve_ignore(args, cfg)
    check_order = _resolve_bool(args.check_order, cfg.check_order)
    strict = _resolve_bool(args.strict, cfg.strict)
    fmt = _resolve_format(args, cfg)

    all_issues: List[Issue] = []
    for file_path in args.files:
        parsed = parse_env_file(file_path)
        all_issues.extend(
            lint_env(parsed, ignore_codes=ignore_codes, check_order=check_order)
        )
    return _emit_issues(
        all_issues,
        command="lint",
        fmt=fmt,
        no_color=args.no_color,
        strict=strict,
        success_message=f"Lint passed ({len(args.files)} file(s)).",
    )


def _cmd_scan(args: argparse.Namespace, cfg: EnvGuardConfig) -> int:
    ignore_codes = _resolve_ignore(args, cfg)
    strict = _resolve_bool(args.strict, cfg.strict)
    fmt = _resolve_format(args, cfg)
    entropy_threshold = (
        args.entropy_threshold
        if args.entropy_threshold is not None
        else (cfg.entropy_threshold if cfg.entropy_threshold is not None else 3.5)
    )
    min_length = (
        args.min_length
        if args.min_length is not None
        else (cfg.min_length if cfg.min_length is not None else 16)
    )
    exclude_dirs: List[str] = list(cfg.exclude)
    if args.exclude:
        for d in args.exclude.split(","):
            cleaned = d.strip()
            if cleaned and cleaned not in exclude_dirs:
                exclude_dirs.append(cleaned)

    issues = scan_paths(
        args.paths,
        entropy_threshold=entropy_threshold,
        min_entropy_length=min_length,
        ignore_codes=ignore_codes,
        exclude_dirs=exclude_dirs or None,
    )
    return _emit_issues(
        issues,
        command="scan",
        fmt=fmt,
        no_color=args.no_color,
        strict=strict,
        success_message="No leaked secrets detected.",
    )


def _cmd_diff(args: argparse.Namespace, cfg: EnvGuardConfig) -> int:
    fmt = _resolve_format(args, cfg)
    example_file = args.example_file or cfg.example or ".env.example"
    env_parsed = parse_env_file(args.env_file)
    example_parsed = parse_env_file(example_file)
    result = diff_env(
        env_parsed,
        example_parsed,
        check_placeholders=args.check_placeholders,
    )
    return _emit_issues(
        result.issues,
        command="diff",
        fmt=fmt,
        no_color=args.no_color,
        strict=not args.allow_extra,
        success_message=f"{args.env_file} and {example_file} are in sync.",
        extra_json={
            "diff": {
                "missing_in_env": result.missing_in_env,
                "extra_in_env": result.extra_in_env,
                "unchanged_placeholders": result.unchanged_placeholders,
            }
        },
    )


def _cmd_sync(args: argparse.Namespace, cfg: EnvGuardConfig) -> int:
    fmt = _resolve_format(args, cfg)
    example_file = args.example_file or cfg.example or ".env.example"
    env_parsed = parse_env_file(args.env_file)
    example_path = Path(example_file)
    existing = parse_env_file(example_path) if example_path.exists() else None

    synced_text = sync_example_text(
        env_parsed,
        existing,
        placeholder_style=args.placeholder_style,
        redact_all=args.redact_all,
        preserve_existing=not args.regenerate,
        prune=args.prune,
    )

    if args.check:
        current_text = example_path.read_text(encoding="utf-8") if example_path.exists() else ""
        if current_text == synced_text:
            if fmt == "json":
                print(json.dumps({"command": "sync", "ok": True, "in_sync": True}, indent=2))
            elif fmt == "sarif":
                print(format_issues_sarif([], tool_version=__version__))
            elif fmt != "github":
                print(f"OK: {example_path} is up to date.")
            return 0
        issue = Issue(
            code="EG204",
            severity="error",
            message=f"{example_path} is out of date with {args.env_file}; run 'envguard sync {args.env_file} {example_path} --write'",
            file=str(example_path),
            line=1,
            column=1,
            rule="example-out-of-date",
        )
        return _emit_issues(
            [issue],
            command="sync",
            fmt=fmt,
            no_color=args.no_color,
            extra_json={"in_sync": False},
        )

    if args.write:
        example_path.write_text(synced_text, encoding="utf-8")
        if fmt == "json":
            print(
                json.dumps(
                    {"command": "sync", "ok": True, "written": str(example_path)},
                    indent=2,
                )
            )
        else:
            print(f"Updated {example_path} from {args.env_file}.")
        return 0

    sys.stdout.write(synced_text)
    return 0


def _cmd_validate(args: argparse.Namespace, cfg: EnvGuardConfig) -> int:
    fmt = _resolve_format(args, cfg)
    schema_file = args.schema_file or cfg.schema or "env.schema.json"
    env_parsed = parse_env_file(args.env_file)
    schema = load_schema(schema_file)
    extra_env = dict(os.environ) if args.include_os_env else None
    issues = validate_env_against_schema(env_parsed, schema, extra_env=extra_env)
    return _emit_issues(
        issues,
        command="validate",
        fmt=fmt,
        no_color=args.no_color,
        strict=True,
        success_message=f"{args.env_file} satisfies schema {schema_file}.",
    )


def _cmd_init_schema(args: argparse.Namespace, _cfg: EnvGuardConfig) -> int:
    parsed = parse_env_file(args.env_file)
    schema_doc = generate_schema_from_env(parsed, title=args.title)
    rendered = json.dumps(schema_doc, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        Path(args.output).write_text(rendered, encoding="utf-8")
        print(f"Generated schema at {args.output}")
    else:
        sys.stdout.write(rendered)
    return 0


def _cmd_check(args: argparse.Namespace, cfg: EnvGuardConfig) -> int:
    env_path = Path(args.env_file)
    parsed = parse_env_file(env_path)
    ignore_codes = _resolve_ignore(args, cfg)
    check_order = _resolve_bool(args.check_order, cfg.check_order)
    strict = _resolve_bool(args.strict, cfg.strict)
    fmt = _resolve_format(args, cfg)
    entropy_threshold = cfg.entropy_threshold if cfg.entropy_threshold is not None else 3.5
    min_length = cfg.min_length if cfg.min_length is not None else 16

    all_issues: List[Issue] = []
    all_issues.extend(lint_env(parsed, ignore_codes=ignore_codes, check_order=check_order))
    all_issues.extend(
        scan_paths(
            [env_path],
            entropy_threshold=entropy_threshold,
            min_entropy_length=min_length,
            ignore_codes=ignore_codes,
        )
    )

    raw_example = args.example or cfg.example
    example_path: Optional[Path] = Path(raw_example) if raw_example else None
    if example_path is None:
        candidate = env_path.parent / ".env.example"
        if candidate.exists() and candidate.resolve() != env_path.resolve():
            example_path = candidate
    if example_path is not None:
        example_parsed = parse_env_file(example_path)
        all_issues.extend(diff_env(parsed, example_parsed).issues)

    raw_schema = args.schema or cfg.schema
    schema_path: Optional[Path] = Path(raw_schema) if raw_schema else None
    if schema_path is None:
        candidate_schema = env_path.parent / "env.schema.json"
        if candidate_schema.exists():
            schema_path = candidate_schema
    if schema_path is not None:
        schema = load_schema(schema_path)
        all_issues.extend(validate_env_against_schema(parsed, schema))

    return _emit_issues(
        all_issues,
        command="check",
        fmt=fmt,
        no_color=args.no_color,
        strict=strict,
        success_message=f"All checks passed for {env_path}.",
    )


def _add_common_output_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--format",
        choices=("text", "json", "github", "sarif"),
        default=None,
        help="Output format (default: text, or configured via .envguard.toml)",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Disable ANSI color output",
    )
    parser.add_argument(
        "--config",
        help="Path to .envguard.toml or pyproject.toml configuration file",
    )
    parser.add_argument(
        "--no-config",
        action="store_true",
        help="Ignore auto-discovered .envguard.toml / pyproject.toml settings",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="envguard",
        description="Zero-dependency CLI for .env linting, secret leak detection, .env.example sync/diff, and JSON Schema validation.",
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # lint
    p_lint = subparsers.add_parser("lint", help="Check .env files for syntax and style issues")
    p_lint.add_argument("files", nargs="+", help="Path(s) to .env file(s)")
    p_lint.add_argument("--strict", action="store_true", help="Treat warnings as errors")
    p_lint.add_argument("--check-order", action="store_true", help="Warn if keys are not alphabetically sorted")
    p_lint.add_argument("--ignore", help="Comma-separated rule codes to ignore (e.g. EG009,EG010)")
    _add_common_output_args(p_lint)
    p_lint.set_defaults(func=_cmd_lint)

    # scan
    p_scan = subparsers.add_parser("scan", help="Scan .env files or directories for leaked secrets")
    p_scan.add_argument("paths", nargs="+", help="File(s) or directory(ies) to scan")
    p_scan.add_argument("--strict", action="store_true", help="Treat warnings (high-entropy candidates) as errors")
    p_scan.add_argument("--entropy-threshold", type=float, default=None, help="Shannon entropy threshold (default: 3.5)")
    p_scan.add_argument("--min-length", type=int, default=None, help="Minimum value length for entropy check (default: 16)")
    p_scan.add_argument("--exclude", help="Comma-separated extra directory names to exclude")
    p_scan.add_argument("--ignore", help="Comma-separated rule codes to ignore (e.g. EG111)")
    _add_common_output_args(p_scan)
    p_scan.set_defaults(func=_cmd_scan)

    # diff
    p_diff = subparsers.add_parser("diff", help="Compare keys between .env and .env.example")
    p_diff.add_argument("env_file", nargs="?", default=".env", help="Path to .env file (default: .env)")
    p_diff.add_argument("example_file", nargs="?", default=None, help="Path to .env.example (default: .env.example)")
    p_diff.add_argument("--check-placeholders", action="store_true", help="Warn when .env still contains template placeholders")
    p_diff.add_argument("--allow-extra", action="store_true", help="Do not fail on extra keys present only in .env")
    _add_common_output_args(p_diff)
    p_diff.set_defaults(func=_cmd_diff)

    # sync
    p_sync = subparsers.add_parser("sync", help="Generate or synchronize .env.example from .env")
    p_sync.add_argument("env_file", nargs="?", default=".env", help="Source .env file (default: .env)")
    p_sync.add_argument("example_file", nargs="?", default=None, help="Target .env.example file (default: .env.example)")
    p_sync.add_argument("--write", action="store_true", help="Write synchronized output to example_file")
    p_sync.add_argument("--check", action="store_true", help="Exit non-zero if example_file is out of date")
    p_sync.add_argument("--prune", action="store_true", help="Remove keys from example_file that are no longer in env_file")
    p_sync.add_argument("--regenerate", action="store_true", help="Regenerate example_file from scratch instead of preserving existing entries")
    p_sync.add_argument("--redact-all", action="store_true", help="Redact all values, including non-sensitive defaults")
    p_sync.add_argument(
        "--placeholder-style",
        choices=("example", "empty", "typed"),
        default="example",
        help="Placeholder style for redacted values (default: example)",
    )
    _add_common_output_args(p_sync)
    p_sync.set_defaults(func=_cmd_sync)

    # validate
    p_val = subparsers.add_parser("validate", help="Validate .env against a JSON Schema file")
    p_val.add_argument("env_file", nargs="?", default=".env", help="Path to .env file (default: .env)")
    p_val.add_argument("schema_file", nargs="?", default=None, help="Path to JSON Schema file (default: env.schema.json)")
    p_val.add_argument("--include-os-env", action="store_true", help="Merge current OS environment variables as fallback values")
    _add_common_output_args(p_val)
    p_val.set_defaults(func=_cmd_validate)

    # init-schema
    p_init = subparsers.add_parser("init-schema", help="Infer a starter JSON Schema from a .env or .env.example file")
    p_init.add_argument("env_file", nargs="?", default=".env.example", help="Source .env or .env.example file")
    p_init.add_argument("-o", "--output", help="Write schema JSON to file instead of stdout")
    p_init.add_argument("--title", default="Environment Configuration", help="Schema title")
    p_init.set_defaults(func=_cmd_init_schema)

    # check (all-in-one)
    p_check = subparsers.add_parser("check", help="Run lint, secret scan, optional diff, and optional schema validation")
    p_check.add_argument("env_file", nargs="?", default=".env", help="Path to .env file (default: .env)")
    p_check.add_argument("--example", help="Path to .env.example file (auto-detected if sibling exists)")
    p_check.add_argument("--schema", help="Path to JSON Schema file (auto-detected if sibling env.schema.json exists)")
    p_check.add_argument("--strict", action="store_true", help="Treat warnings as errors")
    p_check.add_argument("--check-order", action="store_true", help="Check alphabetical key ordering during lint")
    p_check.add_argument("--ignore", help="Comma-separated rule codes to ignore")
    _add_common_output_args(p_check)
    p_check.set_defaults(func=_cmd_check)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        cfg = _load_effective_config(args)
        return int(args.func(args, cfg))
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except (ValueError, json.JSONDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
