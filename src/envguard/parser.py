"""Zero-dependency .env parser preserving line metadata, comments, quotes, and syntax diagnostics."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Dict, List, Optional, Tuple


KEY_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
EXPORT_PREFIX_RE = re.compile(r"^export[ \t]+(.*)$")
INTERPOLATION_RE = re.compile(r"(?<!\\)\$(?:\{([A-Za-z_][A-Za-z0-9_]*)(?::?[-+?][^}]*)?\}|([A-Za-z_][A-Za-z0-9_]*))")
IGNORE_MARKER = "envguard:ignore"


@dataclass
class Issue:
    """Represents a lint, secret, diff, or schema finding."""

    code: str
    severity: str  # "error" | "warning" | "info"
    message: str
    file: str
    line: int = 0
    column: int = 0
    key: Optional[str] = None
    rule: Optional[str] = None

    def to_dict(self) -> Dict[str, object]:
        data: Dict[str, object] = {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "file": self.file,
            "line": self.line,
            "column": self.column,
        }
        if self.key is not None:
            data["key"] = self.key
        if self.rule is not None:
            data["rule"] = self.rule
        return data


@dataclass
class EnvEntry:
    """A parsed key-value assignment from a .env file."""

    key: str
    value: str
    raw_value: str
    line: int
    end_line: int
    quote: Optional[str]  # None, "'", or '"'
    exported: bool = False
    inline_comment: Optional[str] = None
    has_spaces_around_equals: bool = False
    has_trailing_whitespace: bool = False
    ignored: bool = False
    references: List[str] = field(default_factory=list)


@dataclass
class EnvLine:
    """A raw line record in a .env file, used to preserve layout during sync."""

    line_number: int
    kind: str  # "blank" | "comment" | "entry" | "invalid"
    raw: str
    entry: Optional[EnvEntry] = None


@dataclass
class ParsedEnv:
    """Complete parse result for a .env file."""

    source: str
    entries: List[EnvEntry] = field(default_factory=list)
    lines: List[EnvLine] = field(default_factory=list)
    syntax_issues: List[Issue] = field(default_factory=list)

    def to_dict(self) -> Dict[str, str]:
        """Return mapping of key -> final value (last occurrence wins, matching dotenv semantics)."""
        result: Dict[str, str] = {}
        for entry in self.entries:
            result[entry.key] = entry.value
        return result

    def entry_map(self) -> Dict[str, EnvEntry]:
        """Return mapping of key -> last EnvEntry."""
        result: Dict[str, EnvEntry] = {}
        for entry in self.entries:
            result[entry.key] = entry
        return result


def _unescape_double_quoted(raw: str) -> str:
    """Unescape standard dotenv escape sequences inside double quotes."""
    out: List[str] = []
    i = 0
    length = len(raw)
    escapes = {
        "n": "\n",
        "r": "\r",
        "t": "\t",
        '"': '"',
        "\\": "\\",
        "$": "$",
    }
    while i < length:
        ch = raw[i]
        if ch == "\\" and i + 1 < length:
            nxt = raw[i + 1]
            if nxt in escapes:
                out.append(escapes[nxt])
                i += 2
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def _extract_references(value: str, quote: Optional[str]) -> List[str]:
    """Extract variable references like $VAR or ${VAR} unless single-quoted."""
    if quote == "'":
        return []
    refs: List[str] = []
    for match in INTERPOLATION_RE.finditer(value):
        name = match.group(1) or match.group(2)
        if name and name not in refs:
            refs.append(name)
    return refs


def _split_unquoted_comment(raw_value: str) -> Tuple[str, Optional[str]]:
    """Split an unquoted value from an inline comment (# preceded by whitespace)."""
    for idx, ch in enumerate(raw_value):
        if ch == "#" and (idx == 0 or raw_value[idx - 1] in (" ", "\t")):
            return raw_value[:idx], raw_value[idx:].strip()
    return raw_value, None


def _parse_quoted_value(
    lines: List[str],
    start_idx: int,
    raw_after_eq: str,
    quote_char: str,
    source: str,
) -> Tuple[str, str, int, Optional[str], Optional[Issue]]:
    """Parse a single- or double-quoted value, supporting multiline values.

    Returns (decoded_value, raw_value, end_idx, inline_comment, syntax_issue).
    """
    buf: List[str] = []
    idx = start_idx
    segment = raw_after_eq[1:]  # skip opening quote
    escaped = False

    while True:
        pos = 0
        seg_len = len(segment)
        while pos < seg_len:
            ch = segment[pos]
            if quote_char == '"' and escaped:
                buf.append("\\" + ch)
                escaped = False
                pos += 1
                continue
            if quote_char == '"' and ch == "\\":
                escaped = True
                pos += 1
                continue
            if ch == quote_char:
                remainder = segment[pos + 1 :]
                stripped_rem = remainder.strip()
                inline_comment: Optional[str] = None
                issue: Optional[Issue] = None
                if stripped_rem:
                    if stripped_rem.startswith("#"):
                        inline_comment = stripped_rem
                    else:
                        issue = Issue(
                            code="EG004",
                            severity="error",
                            message=f"Unexpected content after closing {quote_char} quote: {stripped_rem!r}",
                            file=source,
                            line=idx + 1,
                            column=pos + 2,
                            rule="trailing-after-quote",
                        )
                raw_inner = "".join(buf)
                decoded = _unescape_double_quoted(raw_inner) if quote_char == '"' else raw_inner
                raw_full = f"{quote_char}{raw_inner}{quote_char}"
                return decoded, raw_full, idx, inline_comment, issue
            buf.append(ch)
            pos += 1

        if escaped:
            buf.append("\\")
            escaped = False

        idx += 1
        if idx >= len(lines):
            raw_inner = "".join(buf)
            decoded = _unescape_double_quoted(raw_inner) if quote_char == '"' else raw_inner
            issue = Issue(
                code="EG003",
                severity="error",
                message=f"Unclosed {quote_char} quote starting at line {start_idx + 1}",
                file=source,
                line=start_idx + 1,
                column=1,
                rule="unclosed-quote",
            )
            return decoded, f"{quote_char}{raw_inner}", len(lines) - 1, None, issue

        buf.append("\n")
        segment = lines[idx]


def parse_env_text(text: str, source: str = "<memory>") -> ParsedEnv:
    """Parse .env content from a string."""
    if text.startswith("\ufeff"):
        text = text[1:]

    raw_lines = text.splitlines()
    parsed = ParsedEnv(source=source)

    idx = 0
    total = len(raw_lines)
    while idx < total:
        raw_line = raw_lines[idx]
        line_no = idx + 1
        stripped = raw_line.strip()

        if not stripped:
            parsed.lines.append(EnvLine(line_number=line_no, kind="blank", raw=raw_line))
            idx += 1
            continue

        if stripped.startswith("#"):
            parsed.lines.append(EnvLine(line_number=line_no, kind="comment", raw=raw_line))
            idx += 1
            continue

        working = raw_line.lstrip(" \t")
        exported = False
        export_match = EXPORT_PREFIX_RE.match(working)
        if export_match:
            exported = True
            working = export_match.group(1)

        if "=" not in working:
            parsed.syntax_issues.append(
                Issue(
                    code="EG001",
                    severity="error",
                    message="Invalid syntax: missing '=' separator in assignment",
                    file=source,
                    line=line_no,
                    column=1,
                    rule="missing-equals",
                )
            )
            parsed.lines.append(EnvLine(line_number=line_no, kind="invalid", raw=raw_line))
            idx += 1
            continue

        raw_key, raw_val_part = working.split("=", 1)
        has_spaces_around_equals = (
            raw_key.endswith((" ", "\t")) or raw_val_part.startswith((" ", "\t"))
        )
        key = raw_key.strip()

        if not key or not KEY_PATTERN.match(key):
            parsed.syntax_issues.append(
                Issue(
                    code="EG002",
                    severity="error",
                    message=f"Invalid environment variable name: {key!r}",
                    file=source,
                    line=line_no,
                    column=1,
                    key=key or None,
                    rule="invalid-key",
                )
            )

        val_trimmed_left = raw_val_part.lstrip(" \t")
        quote: Optional[str] = None
        inline_comment: Optional[str] = None
        end_idx = idx
        has_trailing_ws = False

        if val_trimmed_left.startswith(("'", '"')):
            quote = val_trimmed_left[0]
            value, raw_value, end_idx, inline_comment, q_issue = _parse_quoted_value(
                raw_lines, idx, val_trimmed_left, quote, source
            )
            if q_issue is not None:
                q_issue.key = key or None
                parsed.syntax_issues.append(q_issue)
        else:
            val_no_comment, inline_comment = _split_unquoted_comment(val_trimmed_left)
            if inline_comment is None and val_no_comment != val_no_comment.rstrip(" \t"):
                has_trailing_ws = True
            value = val_no_comment.rstrip(" \t")
            raw_value = value

        ignored = bool(inline_comment and IGNORE_MARKER in inline_comment)
        refs = _extract_references(value, quote)

        entry = EnvEntry(
            key=key,
            value=value,
            raw_value=raw_value,
            line=line_no,
            end_line=end_idx + 1,
            quote=quote,
            exported=exported,
            inline_comment=inline_comment,
            has_spaces_around_equals=has_spaces_around_equals,
            has_trailing_whitespace=has_trailing_ws,
            ignored=ignored,
            references=refs,
        )
        parsed.entries.append(entry)
        raw_chunk = "\n".join(raw_lines[idx : end_idx + 1])
        parsed.lines.append(EnvLine(line_number=line_no, kind="entry", raw=raw_chunk, entry=entry))
        idx = end_idx + 1

    return parsed


def parse_env_file(path: str | Path) -> ParsedEnv:
    """Parse a .env file from disk."""
    file_path = Path(path)
    content = file_path.read_text(encoding="utf-8")
    return parse_env_text(content, source=str(file_path))
