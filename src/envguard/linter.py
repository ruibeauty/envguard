"""Linter for .env syntax and best practices."""

from __future__ import annotations

import re
from typing import Iterable, List, Optional, Set

from envguard.parser import Issue, ParsedEnv

UPPER_SNAKE_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
SHELL_META_RE = re.compile(r"[ \t;&|<>`]")


def lint_env(
    parsed: ParsedEnv,
    *,
    ignore_codes: Optional[Iterable[str]] = None,
    check_order: bool = False,
) -> List[Issue]:
    """Run syntax and style checks on a parsed .env file.

    Rule codes:
      EG001 (error)   - Missing '=' separator
      EG002 (error)   - Invalid variable name
      EG003 (error)   - Unclosed quote
      EG004 (error)   - Unexpected content after closing quote
      EG005 (error)   - Duplicate key definition
      EG006 (warning) - Whitespace around '='
      EG007 (warning) - Key is not UPPER_SNAKE_CASE
      EG008 (warning) - Unquoted value contains whitespace or shell metacharacters
      EG009 (warning) - Empty value assignment
      EG010 (warning) - Trailing whitespace on unquoted value
      EG011 (warning) - Unresolved variable interpolation reference
      EG012 (warning) - Keys are not sorted alphabetically (opt-in via check_order)
    """
    ignored_set: Set[str] = {c.strip().upper() for c in (ignore_codes or []) if c.strip()}
    issues: List[Issue] = []

    for syntax_issue in parsed.syntax_issues:
        if syntax_issue.code not in ignored_set:
            issues.append(syntax_issue)

    seen_keys: dict[str, int] = {}
    defined_keys: Set[str] = {entry.key for entry in parsed.entries if entry.key}
    prev_key: Optional[str] = None

    for entry in parsed.entries:
        if entry.ignored:
            if entry.key and entry.key not in seen_keys:
                seen_keys[entry.key] = entry.line
            prev_key = entry.key or prev_key
            continue

        if entry.key:
            if entry.key in seen_keys:
                issues.append(
                    Issue(
                        code="EG005",
                        severity="error",
                        message=f"Duplicate key '{entry.key}' (first defined at line {seen_keys[entry.key]})",
                        file=parsed.source,
                        line=entry.line,
                        column=1,
                        key=entry.key,
                        rule="duplicate-key",
                    )
                )
            else:
                seen_keys[entry.key] = entry.line

            if not UPPER_SNAKE_RE.match(entry.key) and re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", entry.key):
                issues.append(
                    Issue(
                        code="EG007",
                        severity="warning",
                        message=f"Key '{entry.key}' should use UPPER_SNAKE_CASE",
                        file=parsed.source,
                        line=entry.line,
                        column=1,
                        key=entry.key,
                        rule="upper-snake-case",
                    )
                )

            if check_order and prev_key is not None and entry.key < prev_key:
                issues.append(
                    Issue(
                        code="EG012",
                        severity="warning",
                        message=f"Key '{entry.key}' is out of alphabetical order (after '{prev_key}')",
                        file=parsed.source,
                        line=entry.line,
                        column=1,
                        key=entry.key,
                        rule="alphabetical-order",
                    )
                )
            prev_key = entry.key

        if entry.has_spaces_around_equals:
            issues.append(
                Issue(
                    code="EG006",
                    severity="warning",
                    message=f"Avoid whitespace around '=' for key '{entry.key}'",
                    file=parsed.source,
                    line=entry.line,
                    column=1,
                    key=entry.key or None,
                    rule="spaces-around-equals",
                )
            )

        if entry.quote is None and entry.value and SHELL_META_RE.search(entry.value):
            issues.append(
                Issue(
                    code="EG008",
                    severity="warning",
                    message=f"Unquoted value for '{entry.key}' contains spaces or shell metacharacters; wrap it in quotes",
                    file=parsed.source,
                    line=entry.line,
                    column=1,
                    key=entry.key or None,
                    rule="quote-special-value",
                )
            )

        if entry.value == "" and entry.quote is None:
            issues.append(
                Issue(
                    code="EG009",
                    severity="warning",
                    message=f"Key '{entry.key}' has an empty value",
                    file=parsed.source,
                    line=entry.line,
                    column=1,
                    key=entry.key or None,
                    rule="empty-value",
                )
            )

        if entry.has_trailing_whitespace:
            issues.append(
                Issue(
                    code="EG010",
                    severity="warning",
                    message=f"Trailing whitespace after value for key '{entry.key}'",
                    file=parsed.source,
                    line=entry.line,
                    column=1,
                    key=entry.key or None,
                    rule="trailing-whitespace",
                )
            )

        for ref in entry.references:
            if ref not in defined_keys:
                issues.append(
                    Issue(
                        code="EG011",
                        severity="warning",
                        message=f"Reference '${{{ref}}}' in '{entry.key}' is not defined in this file",
                        file=parsed.source,
                        line=entry.line,
                        column=1,
                        key=entry.key or None,
                        rule="unresolved-reference",
                    )
                )

    filtered = [issue for issue in issues if issue.code not in ignored_set]
    filtered.sort(key=lambda item: (item.line, item.column, item.code))
    return filtered
