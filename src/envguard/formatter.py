"""Output formatters for text, JSON, and GitHub Actions annotations."""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict, Iterable, List, Optional, Sequence

from envguard.parser import Issue


class Ansi:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RED = "\033[31m"
    YELLOW = "\033[33m"
    GREEN = "\033[32m"
    CYAN = "\033[36m"


def should_use_color(no_color: bool = False) -> bool:
    if no_color or os.environ.get("NO_COLOR") is not None:
        return False
    return hasattr(sys.stdout, "isatty") and sys.stdout.isatty()


def _paint(text: str, code: str, use_color: bool) -> str:
    if not use_color:
        return text
    return f"{code}{text}{Ansi.RESET}"


def format_issues_text(
    issues: Sequence[Issue],
    *,
    use_color: bool = False,
    success_message: str = "All checks passed.",
) -> str:
    """Format diagnostic issues as human-readable terminal text."""
    if not issues:
        return _paint(f"OK: {success_message}", Ansi.GREEN, use_color)

    lines: List[str] = []
    errors = 0
    warnings = 0

    for issue in issues:
        if issue.severity == "error":
            errors += 1
            sev_badge = _paint("ERROR", Ansi.RED + Ansi.BOLD, use_color)
        elif issue.severity == "warning":
            warnings += 1
            sev_badge = _paint("WARN ", Ansi.YELLOW + Ansi.BOLD, use_color)
        else:
            sev_badge = _paint("INFO ", Ansi.CYAN, use_color)

        loc = f"{issue.file}:{issue.line}" if issue.line > 0 else issue.file
        if issue.line > 0 and issue.column > 0:
            loc = f"{issue.file}:{issue.line}:{issue.column}"
        loc_fmt = _paint(loc, Ansi.DIM, use_color)
        code_fmt = _paint(issue.code, Ansi.BOLD, use_color)
        lines.append(f"{sev_badge} {code_fmt} {loc_fmt} - {issue.message}")

    summary = f"Summary: {errors} error(s), {warnings} warning(s)."
    summary_color = Ansi.RED if errors else Ansi.YELLOW
    lines.append("")
    lines.append(_paint(summary, summary_color + Ansi.BOLD, use_color))
    return "\n".join(lines)


def format_issues_github(issues: Sequence[Issue]) -> str:
    """Format diagnostic issues as GitHub Actions workflow annotations."""
    lines: List[str] = []
    for issue in issues:
        level = "error" if issue.severity == "error" else "warning"
        parts = [f"file={issue.file}"]
        if issue.line > 0:
            parts.append(f"line={issue.line}")
        if issue.column > 0:
            parts.append(f"col={issue.column}")
        parts.append(f"title={issue.code}")
        meta = ",".join(parts)
        msg = issue.message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        lines.append(f"::{level} {meta}::{msg}")
    return "\n".join(lines)


def format_issues_json(
    issues: Sequence[Issue],
    *,
    command: str,
    ok: bool,
    extra: Optional[Dict[str, Any]] = None,
) -> str:
    """Format diagnostic issues as indented JSON."""
    payload: Dict[str, Any] = {
        "command": command,
        "ok": ok,
        "summary": {
            "total": len(issues),
            "errors": sum(1 for i in issues if i.severity == "error"),
            "warnings": sum(1 for i in issues if i.severity == "warning"),
        },
        "issues": [issue.to_dict() for issue in issues],
    }
    if extra:
        payload.update(extra)
    return json.dumps(payload, indent=2, ensure_ascii=False)


def format_issues_sarif(
    issues: Sequence[Issue],
    *,
    tool_version: str = "0.3.0",
) -> str:
    """Format diagnostic issues as SARIF 2.1.0 JSON for GitHub Code Scanning."""
    rules_by_id: Dict[str, Dict[str, Any]] = {}
    results: List[Dict[str, Any]] = []

    for issue in issues:
        level = "error" if issue.severity == "error" else ("warning" if issue.severity == "warning" else "note")
        rule_name = issue.rule or issue.code
        if issue.code not in rules_by_id:
            rules_by_id[issue.code] = {
                "id": issue.code,
                "name": rule_name,
                "shortDescription": {"text": f"envguard rule {issue.code} ({rule_name})"},
                "defaultConfiguration": {"level": level},
            }

        uri = issue.file.replace("\\", "/")
        if uri.startswith("./"):
            uri = uri[2:]
        region: Dict[str, int] = {
            "startLine": issue.line if issue.line > 0 else 1,
            "startColumn": issue.column if issue.column > 0 else 1,
        }
        results.append(
            {
                "ruleId": issue.code,
                "level": level,
                "message": {"text": issue.message},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": uri},
                            "region": region,
                        }
                    }
                ],
            }
        )

    sarif_doc: Dict[str, Any] = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "envguard",
                        "version": tool_version,
                        "informationUri": "https://github.com/ruibeauty/envguard",
                        "rules": list(rules_by_id.values()),
                    }
                },
                "results": results,
            }
        ],
    }
    return json.dumps(sarif_doc, indent=2, ensure_ascii=False)


def count_severities(issues: Iterable[Issue]) -> tuple[int, int]:
    errors = 0
    warnings = 0
    for issue in issues:
        if issue.severity == "error":
            errors += 1
        elif issue.severity == "warning":
            warnings += 1
    return errors, warnings
