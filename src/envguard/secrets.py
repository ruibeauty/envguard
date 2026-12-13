"""Secret leak detection for .env files and source trees."""

from __future__ import annotations

from dataclasses import dataclass
import math
import os
from pathlib import Path
import re
from typing import Iterable, List, Optional, Sequence, Set, Tuple
from urllib.parse import urlsplit

from envguard.parser import IGNORE_MARKER, Issue, ParsedEnv, parse_env_text


@dataclass(frozen=True)
class SecretPattern:
    code: str
    rule: str
    description: str
    regex: re.Pattern[str]
    severity: str = "error"


SECRET_PATTERNS: Tuple[SecretPattern, ...] = (
    SecretPattern(
        code="EG101",
        rule="aws-access-key",
        description="AWS Access Key ID detected",
        regex=re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ),
    SecretPattern(
        code="EG102",
        rule="github-token",
        description="GitHub Personal Access Token detected",
        regex=re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36}\b|\bgithub_pat_[A-Za-z0-9_]{22,82}\b"),
    ),
    SecretPattern(
        code="EG103",
        rule="openai-api-key",
        description="OpenAI API key detected",
        regex=re.compile(r"\bsk-(?!ant-)(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}\b"),
    ),
    SecretPattern(
        code="EG104",
        rule="anthropic-api-key",
        description="Anthropic API key detected",
        regex=re.compile(r"\bsk-ant-(?:api\d{2}-)?[A-Za-z0-9_-]{20,}\b"),
    ),
    SecretPattern(
        code="EG105",
        rule="stripe-secret-key",
        description="Stripe live secret/restricted key detected",
        regex=re.compile(r"\b(?:sk|rk)_live_[0-9a-zA-Z]{16,}\b"),
    ),
    SecretPattern(
        code="EG106",
        rule="slack-token",
        description="Slack API token or webhook detected",
        regex=re.compile(
            r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b|https://hooks\.slack\.com/services/T[A-Z0-9]+/B[A-Z0-9]+/[A-Za-z0-9]+"
        ),
    ),
    SecretPattern(
        code="EG107",
        rule="google-api-key",
        description="Google API key detected",
        regex=re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    ),
    SecretPattern(
        code="EG108",
        rule="private-key",
        description="Private key block detected",
        regex=re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"),
    ),
    SecretPattern(
        code="EG109",
        rule="jwt-token",
        description="JSON Web Token (JWT) detected",
        regex=re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
    ),
    SecretPattern(
        code="EG112",
        rule="gitlab-token",
        description="GitLab Personal Access Token detected",
        regex=re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}\b"),
    ),
    SecretPattern(
        code="EG113",
        rule="pypi-token",
        description="PyPI API token detected",
        regex=re.compile(r"\bpypi-AgEIcHlwaS5vcmc[A-Za-z0-9_-]{50,}\b"),
    ),
    SecretPattern(
        code="EG114",
        rule="npm-token",
        description="npm access token detected",
        regex=re.compile(r"\bnpm_[A-Za-z0-9]{36}\b"),
    ),
    SecretPattern(
        code="EG115",
        rule="sendgrid-api-key",
        description="SendGrid API key detected",
        regex=re.compile(r"\bSG\.[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}\b"),
    ),
)

SENSITIVE_KEY_RE = re.compile(
    r"(?:^|_)(?:SECRET|TOKEN|PASSWORD|PASSWD|PWD|API_?KEY|PRIVATE_?KEY|ACCESS_?KEY|AUTH|CREDENTIAL|SIGNING_?KEY|ENCRYPTION_?KEY|CLIENT_?SECRET|DATABASE_?URL|DB_?PASS(?:WORD)?|REDIS_?URL|MONGO(?:DB)?_?URI|DSN)(?:$|_)",
    re.IGNORECASE,
)

PLACEHOLDER_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"^\s*$"),
    re.compile(r"^\$\{?[A-Za-z_][A-Za-z0-9_]*\}?$"),
    re.compile(r"^<[^>]+>$"),
    re.compile(r"^\{\{[^}]+\}\}$"),
    re.compile(r"^\{[A-Za-z_][A-Za-z0-9_.]*\}$"),
    re.compile(r"^(?:your[_-]?.*|replace[_-]?.*|change[_-]?me|changeme|example|sample|dummy|test|fake|placeholder|todo|tbd|none|null|redacted|secret_here)$", re.IGNORECASE),
    re.compile(r"^[xX*]{4,}$"),
    re.compile(r"^(?:true|false|yes|no|0|1)$", re.IGNORECASE),
)

DB_SCHEMES = {"postgres", "postgresql", "mysql", "mariadb", "mongodb", "mongodb+srv", "redis", "rediss", "amqp", "amqps", "mssql"}

DEFAULT_EXCLUDE_DIRS: Set[str] = {
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
    ".tox",
}

ENV_FILENAME_RE = re.compile(r"^\.env(?:\..+)?$|^.+\.env$")


def shannon_entropy(value: str) -> float:
    """Compute Shannon entropy (bits per character) of a string."""
    if not value:
        return 0.0
    counts: dict[str, int] = {}
    for ch in value:
        counts[ch] = counts.get(ch, 0) + 1
    length = len(value)
    return -sum((count / length) * math.log2(count / length) for count in counts.values())


def mask_secret(value: str) -> str:
    """Return a safe masked preview of a secret value."""
    cleaned = value.strip()
    if len(cleaned) <= 8:
        return "*" * max(len(cleaned), 4)
    return f"{cleaned[:4]}****{cleaned[-4:]}"


def is_placeholder(value: str) -> bool:
    """Return True if value looks like a safe placeholder rather than a live secret."""
    stripped = value.strip()
    if not stripped:
        return True
    for pattern in PLACEHOLDER_PATTERNS:
        if pattern.match(stripped):
            return True
    lower = stripped.lower()
    if any(token in lower for token in ("your_", "your-", "changeme", "change_me", "placeholder", "_here", "-here")):
        return True
    return False


def is_sensitive_key(key: str) -> bool:
    """Return True if a key name typically holds credentials or secrets."""
    return bool(SENSITIVE_KEY_RE.search(key))


def _has_embedded_url_password(value: str) -> Optional[str]:
    """Detect database/service URLs containing a real embedded password."""
    if "://" not in value:
        return None
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    if parts.scheme.lower() not in DB_SCHEMES:
        return None
    if parts.password and not is_placeholder(parts.password):
        return parts.password
    return None


def scan_env(
    parsed: ParsedEnv,
    *,
    entropy_threshold: float = 3.5,
    min_entropy_length: int = 16,
    ignore_codes: Optional[Iterable[str]] = None,
) -> List[Issue]:
    """Scan a parsed .env file for leaked secrets and embedded credentials."""
    ignored_set: Set[str] = {c.strip().upper() for c in (ignore_codes or []) if c.strip()}
    issues: List[Issue] = []

    for entry in parsed.entries:
        if entry.ignored:
            continue

        val = entry.value
        if not val or is_placeholder(val):
            continue

        matched_specific = False
        for pattern in SECRET_PATTERNS:
            match = pattern.regex.search(val)
            if match:
                matched_specific = True
                issues.append(
                    Issue(
                        code=pattern.code,
                        severity=pattern.severity,
                        message=f"{pattern.description} in '{entry.key}' ({mask_secret(match.group(0))})",
                        file=parsed.source,
                        line=entry.line,
                        column=1,
                        key=entry.key,
                        rule=pattern.rule,
                    )
                )

        embedded_pwd = _has_embedded_url_password(val)
        if embedded_pwd is not None:
            matched_specific = True
            issues.append(
                Issue(
                    code="EG110",
                    severity="error",
                    message=f"Embedded credential detected in connection URL '{entry.key}' ({mask_secret(embedded_pwd)})",
                    file=parsed.source,
                    line=entry.line,
                    column=1,
                    key=entry.key,
                    rule="embedded-url-password",
                )
            )

        if not matched_specific and is_sensitive_key(entry.key):
            if "://" in val:
                try:
                    url_parts = urlsplit(val)
                    if url_parts.scheme and url_parts.netloc and not url_parts.password:
                        continue
                except ValueError:
                    pass
            entropy = shannon_entropy(val)
            if len(val) >= min_entropy_length and entropy >= entropy_threshold:
                issues.append(
                    Issue(
                        code="EG111",
                        severity="warning",
                        message=(
                            f"High-entropy secret candidate in '{entry.key}' "
                            f"(entropy={entropy:.2f}, preview={mask_secret(val)})"
                        ),
                        file=parsed.source,
                        line=entry.line,
                        column=1,
                        key=entry.key,
                        rule="high-entropy-secret",
                    )
                )

    filtered = [issue for issue in issues if issue.code not in ignored_set]
    filtered.sort(key=lambda item: (item.line, item.column, item.code))
    return filtered


def _is_binary_bytes(sample: bytes) -> bool:
    return b"\x00" in sample


def scan_text_lines(
    text: str,
    source: str,
    *,
    ignore_codes: Optional[Iterable[str]] = None,
) -> List[Issue]:
    """Scan arbitrary text file lines for known secret patterns and URL credentials."""
    ignored_set: Set[str] = {c.strip().upper() for c in (ignore_codes or []) if c.strip()}
    issues: List[Issue] = []

    for idx, line in enumerate(text.splitlines(), start=1):
        if IGNORE_MARKER in line:
            continue
        for pattern in SECRET_PATTERNS:
            for match in pattern.regex.finditer(line):
                token = match.group(0)
                if is_placeholder(token):
                    continue
                issues.append(
                    Issue(
                        code=pattern.code,
                        severity=pattern.severity,
                        message=f"{pattern.description} ({mask_secret(token)})",
                        file=source,
                        line=idx,
                        column=match.start() + 1,
                        rule=pattern.rule,
                    )
                )

        # Also catch connection URLs with embedded credentials in arbitrary config/source files
        for url_match in re.finditer(r"(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|rediss?|amqps?|mssql)://[^\s'\"`]+", line, re.IGNORECASE):
            pwd = _has_embedded_url_password(url_match.group(0))
            if pwd is not None:
                issues.append(
                    Issue(
                        code="EG110",
                        severity="error",
                        message=f"Embedded credential detected in connection URL ({mask_secret(pwd)})",
                        file=source,
                        line=idx,
                        column=url_match.start() + 1,
                        rule="embedded-url-password",
                    )
                )

    return [issue for issue in issues if issue.code not in ignored_set]


def _looks_like_env_file(path: Path) -> bool:
    return bool(ENV_FILENAME_RE.match(path.name))


def scan_paths(
    paths: Sequence[str | Path],
    *,
    entropy_threshold: float = 3.5,
    min_entropy_length: int = 16,
    ignore_codes: Optional[Iterable[str]] = None,
    exclude_dirs: Optional[Iterable[str]] = None,
) -> List[Issue]:
    """Scan one or more files or directories for leaked secrets."""
    excluded = set(DEFAULT_EXCLUDE_DIRS)
    if exclude_dirs:
        excluded.update(exclude_dirs)

    files_to_scan: List[Path] = []
    for raw_target in paths:
        target = Path(raw_target)
        if target.is_file():
            files_to_scan.append(target)
        elif target.is_dir():
            for root, dirs, filenames in os.walk(target):
                dirs[:] = sorted(d for d in dirs if d not in excluded)
                for filename in sorted(filenames):
                    files_to_scan.append(Path(root) / filename)
        else:
            raise FileNotFoundError(f"Path not found: {target}")

    all_issues: List[Issue] = []
    for file_path in files_to_scan:
        try:
            raw_bytes = file_path.read_bytes()
        except OSError:
            continue
        if _is_binary_bytes(raw_bytes[:4096]):
            continue
        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            text = raw_bytes.decode("utf-8", errors="replace")

        if _looks_like_env_file(file_path):
            parsed = parse_env_text(text, source=str(file_path))
            all_issues.extend(
                scan_env(
                    parsed,
                    entropy_threshold=entropy_threshold,
                    min_entropy_length=min_entropy_length,
                    ignore_codes=ignore_codes,
                )
            )
        else:
            all_issues.extend(
                scan_text_lines(text, source=str(file_path), ignore_codes=ignore_codes)
            )

    return all_issues
