"""Diff and synchronization utilities between .env and .env.example files."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Dict, List, Optional
from urllib.parse import urlsplit, urlunsplit

from envguard.parser import EnvEntry, Issue, ParsedEnv
from envguard.secrets import SECRET_PATTERNS, is_placeholder, is_sensitive_key


SAFE_DEFAULT_KEYS = {
    "APP_ENV",
    "NODE_ENV",
    "FLASK_ENV",
    "DJANGO_ENV",
    "ENVIRONMENT",
    "ENV",
    "HOST",
    "BIND_HOST",
    "PORT",
    "APP_PORT",
    "LOG_LEVEL",
    "DEBUG",
    "TZ",
    "TIMEZONE",
    "WORKERS",
    "TIMEOUT",
}


@dataclass
class DiffResult:
    """Comparison result between a .env file and a .env.example template."""

    env_file: str
    example_file: str
    missing_in_env: List[str] = field(default_factory=list)
    extra_in_env: List[str] = field(default_factory=list)
    unchanged_placeholders: List[str] = field(default_factory=list)
    issues: List[Issue] = field(default_factory=list)

    @property
    def is_synced(self) -> bool:
        return not self.missing_in_env and not self.extra_in_env and not self.unchanged_placeholders

    def to_dict(self) -> Dict[str, object]:
        return {
            "env_file": self.env_file,
            "example_file": self.example_file,
            "is_synced": self.is_synced,
            "missing_in_env": self.missing_in_env,
            "extra_in_env": self.extra_in_env,
            "unchanged_placeholders": self.unchanged_placeholders,
            "issues": [issue.to_dict() for issue in self.issues],
        }


def diff_env(
    env_parsed: ParsedEnv,
    example_parsed: ParsedEnv,
    *,
    check_placeholders: bool = False,
) -> DiffResult:
    """Compare a .env file against a .env.example file."""
    env_map = env_parsed.entry_map()
    example_map = example_parsed.entry_map()

    missing_in_env = [key for key in example_map if key not in env_map]
    extra_in_env = [key for key in env_map if key not in example_map]
    unchanged_placeholders: List[str] = []
    issues: List[Issue] = []

    for key in missing_in_env:
        ex_entry = example_map[key]
        issues.append(
            Issue(
                code="EG201",
                severity="error",
                message=f"Key '{key}' is defined in {example_parsed.source} but missing from {env_parsed.source}",
                file=env_parsed.source,
                line=ex_entry.line,
                column=1,
                key=key,
                rule="missing-key",
            )
        )

    for key in extra_in_env:
        env_entry = env_map[key]
        issues.append(
            Issue(
                code="EG202",
                severity="warning",
                message=f"Key '{key}' is defined in {env_parsed.source} but missing from {example_parsed.source}",
                file=env_parsed.source,
                line=env_entry.line,
                column=1,
                key=key,
                rule="extra-key",
            )
        )

    if check_placeholders:
        for key, env_entry in env_map.items():
            if key in example_map:
                ex_val = example_map[key].value
                if ex_val and env_entry.value == ex_val and (is_sensitive_key(key) or is_placeholder(ex_val)):
                    unchanged_placeholders.append(key)
                    issues.append(
                        Issue(
                            code="EG203",
                            severity="warning",
                            message=f"Key '{key}' in {env_parsed.source} still has the template placeholder value",
                            file=env_parsed.source,
                            line=env_entry.line,
                            column=1,
                            key=key,
                            rule="unchanged-placeholder",
                        )
                    )

    return DiffResult(
        env_file=env_parsed.source,
        example_file=example_parsed.source,
        missing_in_env=missing_in_env,
        extra_in_env=extra_in_env,
        unchanged_placeholders=unchanged_placeholders,
        issues=issues,
    )


def _redact_url_password(value: str) -> Optional[str]:
    """If value is a URL with credentials, replace credentials with placeholders."""
    if "://" not in value:
        return None
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    if not parts.hostname:
        return None
    if parts.username or parts.password:
        host = parts.hostname
        if parts.port:
            host = f"{host}:{parts.port}"
        user = parts.username or "user"
        netloc = f"{user}:your_password_here@{host}"
        return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
    return None


def _looks_like_secret_value(key: str, value: str) -> bool:
    if is_sensitive_key(key):
        return True
    for pattern in SECRET_PATTERNS:
        if pattern.regex.search(value):
            return True
    return False


def _format_placeholder(entry: EnvEntry, *, placeholder_style: str, redact_all: bool) -> str:
    """Produce a safe template value for .env.example."""
    key = entry.key
    val = entry.value

    if not redact_all and key.upper() in SAFE_DEFAULT_KEYS and not _looks_like_secret_value(key, val):
        return _quote_if_needed(val, entry.quote)

    redacted_url = _redact_url_password(val)
    if redacted_url is not None and not redact_all:
        return _quote_if_needed(redacted_url, entry.quote)

    if not redact_all and not _looks_like_secret_value(key, val):
        # Preserve obviously non-secret scalars like booleans, ports, or short non-secret words
        if val.lower() in ("true", "false") or re.fullmatch(r"\d{1,6}", val):
            return val

    if placeholder_style == "empty":
        return ""
    if placeholder_style == "typed":
        if val.lower() in ("true", "false"):
            return "false"
        if re.fullmatch(r"-?\d+", val):
            return "0"
        if "://" in val:
            return "https://example.com"
        return f"your_{key.lower()}_here"
    # Default: "example"
    return f"your_{key.lower()}_here"


def _quote_if_needed(value: str, original_quote: Optional[str]) -> str:
    if original_quote in ('"', "'"):
        if original_quote == '"':
            escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
            return f'"{escaped}"'
        return f"'{value}'"
    if any(ch in value for ch in (" ", "\t", "#", "\n")):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return f'"{escaped}"'
    return value


def sync_example_text(
    env_parsed: ParsedEnv,
    existing_example: Optional[ParsedEnv] = None,
    *,
    placeholder_style: str = "example",
    redact_all: bool = False,
    preserve_existing: bool = True,
    prune: bool = False,
) -> str:
    """Generate synchronized .env.example text from a parsed .env file.

    When existing_example is provided and preserve_existing=True, existing comments,
    ordering, and sanitized values in .env.example are preserved while new keys from
    .env are appended (and stale keys are optionally pruned if prune=True).
    """
    if existing_example is not None and preserve_existing:
        env_map = env_parsed.entry_map()
        existing_keys = set(existing_example.entry_map().keys())
        out_lines: List[str] = []

        for line_rec in existing_example.lines:
            if line_rec.kind == "entry" and line_rec.entry is not None:
                if prune and line_rec.entry.key not in env_map:
                    continue
                out_lines.append(line_rec.raw)
            else:
                out_lines.append(line_rec.raw)

        new_entries = [entry for entry in env_parsed.entries if entry.key not in existing_keys]
        if new_entries:
            if out_lines and out_lines[-1].strip() != "":
                out_lines.append("")
            seen_new = set()
            for entry in new_entries:
                if not entry.key or entry.key in seen_new:
                    continue
                seen_new.add(entry.key)
                prefix = "export " if entry.exported else ""
                placeholder = _format_placeholder(
                    entry, placeholder_style=placeholder_style, redact_all=redact_all
                )
                out_lines.append(f"{prefix}{entry.key}={placeholder}")

        return "\n".join(out_lines).rstrip("\n") + "\n"

    # Fresh generation mirroring .env structure (comments, blank lines, order)
    out_lines = []
    seen_keys = set()
    for line_rec in env_parsed.lines:
        if line_rec.kind in ("blank", "comment"):
            out_lines.append(line_rec.raw)
        elif line_rec.kind == "entry" and line_rec.entry is not None:
            entry = line_rec.entry
            if not entry.key or entry.key in seen_keys:
                continue
            seen_keys.add(entry.key)
            prefix = "export " if entry.exported else ""
            placeholder = _format_placeholder(
                entry, placeholder_style=placeholder_style, redact_all=redact_all
            )
            out_lines.append(f"{prefix}{entry.key}={placeholder}")

    return "\n".join(out_lines).rstrip("\n") + "\n"
