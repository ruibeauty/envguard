"""Zero-dependency JSON Schema validator and generator tailored for .env files."""

from __future__ import annotations

from datetime import date, datetime
import ipaddress
import json
import math
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union
from urllib.parse import urlsplit
import uuid

from envguard.parser import Issue, ParsedEnv

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$"
)
BOOL_TRUE = {"true", "1", "yes", "on"}
BOOL_FALSE = {"false", "0", "no", "off"}


def load_schema(path: str | Path) -> Dict[str, Any]:
    """Load and parse a JSON Schema file."""
    schema_path = Path(path)
    data = json.loads(schema_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"JSON Schema root must be an object: {schema_path}")
    return data


def _coerce_single_type(raw: str, expected_type: str) -> Tuple[bool, Any]:
    """Attempt to coerce an environment variable string to a JSON Schema type."""
    if expected_type == "string":
        return True, raw
    if expected_type == "null":
        if raw == "" or raw.lower() == "null":
            return True, None
        return False, raw
    if expected_type == "boolean":
        low = raw.strip().lower()
        if low in BOOL_TRUE:
            return True, True
        if low in BOOL_FALSE:
            return True, False
        return False, raw
    if expected_type == "integer":
        stripped = raw.strip()
        if re.fullmatch(r"[+-]?\d+", stripped):
            return True, int(stripped)
        return False, raw
    if expected_type == "number":
        stripped = raw.strip()
        if not stripped:
            return False, raw
        try:
            num = float(stripped)
        except ValueError:
            return False, raw
        if math.isnan(num) or math.isinf(num):
            return False, raw
        if re.fullmatch(r"[+-]?\d+", stripped):
            return True, int(stripped)
        return True, num
    if expected_type == "array":
        stripped = raw.strip()
        if stripped.startswith("["):
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError:
                return False, raw
            if isinstance(parsed, list):
                return True, parsed
            return False, raw
        if stripped == "":
            return True, []
        return True, [item.strip() for item in stripped.split(",")]
    if expected_type == "object":
        stripped = raw.strip()
        if not stripped.startswith("{"):
            return False, raw
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError:
            return False, raw
        if isinstance(parsed, dict):
            return True, parsed
        return False, raw
    return False, raw


def _coerce_value(raw: str, schema: Mapping[str, Any]) -> Tuple[bool, Any, Optional[str]]:
    """Coerce raw string according to schema['type'].

    Returns (ok, coerced_value, error_message).
    """
    if "type" not in schema:
        return True, raw, None

    expected = schema["type"]
    if isinstance(expected, str):
        ok, coerced = _coerce_single_type(raw, expected)
        if ok:
            return True, coerced, None
        return False, raw, f"expected type '{expected}', got {raw!r}"

    if isinstance(expected, list):
        # Prefer more specific types before falling back to string
        ordered = [t for t in expected if t != "string"] + ([t for t in expected if t == "string"])
        for candidate in ordered:
            ok, coerced = _coerce_single_type(raw, candidate)
            if ok:
                return True, coerced, None
        return False, raw, f"expected one of types {expected}, got {raw!r}"

    return True, raw, None


def _validate_format(value: Any, fmt: str) -> Optional[str]:
    """Validate string/int value against supported JSON Schema formats."""
    s = str(value).strip()
    if fmt in ("uri", "url"):
        parts = urlsplit(s)
        if not parts.scheme or not parts.netloc:
            return f"value {s!r} is not a valid {fmt}"
        return None
    if fmt == "email":
        if not EMAIL_RE.match(s):
            return f"value {s!r} is not a valid email address"
        return None
    if fmt == "ipv4":
        try:
            ipaddress.IPv4Address(s)
        except ValueError:
            return f"value {s!r} is not a valid IPv4 address"
        return None
    if fmt == "ipv6":
        try:
            ipaddress.IPv6Address(s)
        except ValueError:
            return f"value {s!r} is not a valid IPv6 address"
        return None
    if fmt == "uuid":
        try:
            uuid.UUID(s)
        except ValueError:
            return f"value {s!r} is not a valid UUID"
        return None
    if fmt == "hostname":
        if not HOSTNAME_RE.match(s):
            return f"value {s!r} is not a valid hostname"
        return None
    if fmt == "date":
        try:
            date.fromisoformat(s)
        except ValueError:
            return f"value {s!r} is not a valid ISO date (YYYY-MM-DD)"
        return None
    if fmt == "date-time":
        try:
            datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return f"value {s!r} is not a valid ISO date-time"
        return None
    if fmt == "port":
        if not re.fullmatch(r"\d+", s) or not (1 <= int(s) <= 65535):
            return f"value {s!r} is not a valid TCP/UDP port (1-65535)"
        return None
    return None


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _validate_value_against_schema(
    key: str,
    raw_value: str,
    prop_schema: Mapping[str, Any],
    source: str,
    line: int,
    *,
    already_coerced: bool = False,
    value_override: Any = None,
) -> List[Issue]:
    """Validate a single environment variable against its property schema."""
    issues: List[Issue] = []

    if already_coerced:
        value = value_override
        type_ok = True
    else:
        type_ok, value, type_err = _coerce_value(raw_value, prop_schema)
        if not type_ok and type_err is not None:
            issues.append(
                Issue(
                    code="EG302",
                    severity="error",
                    message=f"Schema type mismatch for '{key}': {type_err}",
                    file=source,
                    line=line,
                    column=1,
                    key=key,
                    rule="schema-type",
                )
            )
            return issues

    if "const" in prop_schema:
        const_val = prop_schema["const"]
        if value != const_val and raw_value != str(const_val):
            issues.append(
                Issue(
                    code="EG303",
                    severity="error",
                    message=f"Key '{key}' must equal constant {const_val!r}, got {value!r}",
                    file=source,
                    line=line,
                    column=1,
                    key=key,
                    rule="schema-const",
                )
            )

    if "enum" in prop_schema:
        allowed = prop_schema["enum"]
        if isinstance(allowed, list):
            if not any(
                (type(value) is type(opt) and value == opt)
                or (_is_number(value) and _is_number(opt) and value == opt)
                for opt in allowed
            ):
                issues.append(
                    Issue(
                        code="EG304",
                        severity="error",
                        message=f"Key '{key}' must be one of {allowed!r}, got {value!r}",
                        file=source,
                        line=line,
                        column=1,
                        key=key,
                        rule="schema-enum",
                    )
                )

    if isinstance(value, str):
        if "minLength" in prop_schema and len(value) < int(prop_schema["minLength"]):
            issues.append(
                Issue(
                    code="EG305",
                    severity="error",
                    message=(
                        f"Key '{key}' length ({len(value)}) is less than "
                        f"minLength ({prop_schema['minLength']})"
                    ),
                    file=source,
                    line=line,
                    column=1,
                    key=key,
                    rule="schema-min-length",
                )
            )
        if "maxLength" in prop_schema and len(value) > int(prop_schema["maxLength"]):
            issues.append(
                Issue(
                    code="EG305",
                    severity="error",
                    message=(
                        f"Key '{key}' length ({len(value)}) exceeds "
                        f"maxLength ({prop_schema['maxLength']})"
                    ),
                    file=source,
                    line=line,
                    column=1,
                    key=key,
                    rule="schema-max-length",
                )
            )
        if "pattern" in prop_schema:
            pattern = str(prop_schema["pattern"])
            if not re.search(pattern, value):
                issues.append(
                    Issue(
                        code="EG306",
                        severity="error",
                        message=f"Key '{key}' does not match required pattern {pattern!r}",
                        file=source,
                        line=line,
                        column=1,
                        key=key,
                        rule="schema-pattern",
                    )
                )

    if _is_number(value):
        if "minimum" in prop_schema and value < prop_schema["minimum"]:
            issues.append(
                Issue(
                    code="EG307",
                    severity="error",
                    message=f"Key '{key}' value ({value}) is less than minimum ({prop_schema['minimum']})",
                    file=source,
                    line=line,
                    column=1,
                    key=key,
                    rule="schema-minimum",
                )
            )
        if "maximum" in prop_schema and value > prop_schema["maximum"]:
            issues.append(
                Issue(
                    code="EG307",
                    severity="error",
                    message=f"Key '{key}' value ({value}) exceeds maximum ({prop_schema['maximum']})",
                    file=source,
                    line=line,
                    column=1,
                    key=key,
                    rule="schema-maximum",
                )
            )
        if "exclusiveMinimum" in prop_schema and value <= prop_schema["exclusiveMinimum"]:
            issues.append(
                Issue(
                    code="EG307",
                    severity="error",
                    message=(
                        f"Key '{key}' value ({value}) must be greater than "
                        f"{prop_schema['exclusiveMinimum']}"
                    ),
                    file=source,
                    line=line,
                    column=1,
                    key=key,
                    rule="schema-exclusive-minimum",
                )
            )
        if "exclusiveMaximum" in prop_schema and value >= prop_schema["exclusiveMaximum"]:
            issues.append(
                Issue(
                    code="EG307",
                    severity="error",
                    message=(
                        f"Key '{key}' value ({value}) must be less than "
                        f"{prop_schema['exclusiveMaximum']}"
                    ),
                    file=source,
                    line=line,
                    column=1,
                    key=key,
                    rule="schema-exclusive-maximum",
                )
            )
        if "multipleOf" in prop_schema:
            divisor = prop_schema["multipleOf"]
            if divisor and abs((value / divisor) - round(value / divisor)) > 1e-9:
                issues.append(
                    Issue(
                        code="EG307",
                        severity="error",
                        message=f"Key '{key}' value ({value}) must be a multiple of {divisor}",
                        file=source,
                        line=line,
                        column=1,
                        key=key,
                        rule="schema-multiple-of",
                    )
                )

    if isinstance(value, list):
        if "minItems" in prop_schema and len(value) < int(prop_schema["minItems"]):
            issues.append(
                Issue(
                    code="EG308",
                    severity="error",
                    message=f"Key '{key}' has {len(value)} items, fewer than minItems ({prop_schema['minItems']})",
                    file=source,
                    line=line,
                    column=1,
                    key=key,
                    rule="schema-min-items",
                )
            )
        if "maxItems" in prop_schema and len(value) > int(prop_schema["maxItems"]):
            issues.append(
                Issue(
                    code="EG308",
                    severity="error",
                    message=f"Key '{key}' has {len(value)} items, exceeding maxItems ({prop_schema['maxItems']})",
                    file=source,
                    line=line,
                    column=1,
                    key=key,
                    rule="schema-max-items",
                )
            )
        if prop_schema.get("uniqueItems"):
            serialized = [json.dumps(item, sort_keys=True) for item in value]
            if len(set(serialized)) != len(serialized):
                issues.append(
                    Issue(
                        code="EG308",
                        severity="error",
                        message=f"Key '{key}' array items must be unique",
                        file=source,
                        line=line,
                        column=1,
                        key=key,
                        rule="schema-unique-items",
                    )
                )
        if "items" in prop_schema and isinstance(prop_schema["items"], dict):
            item_schema = prop_schema["items"]
            for idx, item in enumerate(value):
                item_raw = item if isinstance(item, str) else json.dumps(item)
                item_issues = _validate_value_against_schema(
                    f"{key}[{idx}]",
                    item_raw,
                    item_schema,
                    source,
                    line,
                )
                issues.extend(item_issues)

    if "format" in prop_schema and value is not None:
        fmt_err = _validate_format(value, str(prop_schema["format"]))
        if fmt_err:
            issues.append(
                Issue(
                    code="EG309",
                    severity="error",
                    message=f"Schema format error for '{key}': {fmt_err}",
                    file=source,
                    line=line,
                    column=1,
                    key=key,
                    rule="schema-format",
                )
            )

    if "allOf" in prop_schema and isinstance(prop_schema["allOf"], list):
        for sub in prop_schema["allOf"]:
            if isinstance(sub, dict):
                issues.extend(
                    _validate_value_against_schema(key, raw_value, sub, source, line)
                )

    if "anyOf" in prop_schema and isinstance(prop_schema["anyOf"], list):
        branch_ok = any(
            not _validate_value_against_schema(key, raw_value, sub, source, line)
            for sub in prop_schema["anyOf"]
            if isinstance(sub, dict)
        )
        if not branch_ok:
            issues.append(
                Issue(
                    code="EG310",
                    severity="error",
                    message=f"Key '{key}' did not match any schema in 'anyOf'",
                    file=source,
                    line=line,
                    column=1,
                    key=key,
                    rule="schema-any-of",
                )
            )

    if "oneOf" in prop_schema and isinstance(prop_schema["oneOf"], list):
        matches = sum(
            1
            for sub in prop_schema["oneOf"]
            if isinstance(sub, dict)
            and not _validate_value_against_schema(key, raw_value, sub, source, line)
        )
        if matches != 1:
            issues.append(
                Issue(
                    code="EG310",
                    severity="error",
                    message=f"Key '{key}' matched {matches} schemas in 'oneOf' (expected exactly 1)",
                    file=source,
                    line=line,
                    column=1,
                    key=key,
                    rule="schema-one-of",
                )
            )

    if "not" in prop_schema and isinstance(prop_schema["not"], dict):
        if not _validate_value_against_schema(key, raw_value, prop_schema["not"], source, line):
            issues.append(
                Issue(
                    code="EG310",
                    severity="error",
                    message=f"Key '{key}' must not match disallowed 'not' schema",
                    file=source,
                    line=line,
                    column=1,
                    key=key,
                    rule="schema-not",
                )
            )

    return issues


def validate_env_against_schema(
    parsed: ParsedEnv,
    schema: Mapping[str, Any],
    *,
    extra_env: Optional[Mapping[str, str]] = None,
) -> List[Issue]:
    """Validate a parsed .env file (optionally merged with os.environ) against a JSON Schema."""
    issues: List[Issue] = []

    entry_map = parsed.entry_map()
    values: Dict[str, str] = {}
    if extra_env:
        values.update(extra_env)
    for key, entry in entry_map.items():
        values[key] = entry.value

    properties = schema.get("properties", {})
    if not isinstance(properties, dict):
        raise ValueError("JSON Schema 'properties' must be an object")

    pattern_properties = schema.get("patternProperties", {})
    if not isinstance(pattern_properties, dict):
        pattern_properties = {}

    required_keys = schema.get("required", [])
    if isinstance(required_keys, list):
        for req_key in required_keys:
            if req_key not in values:
                issues.append(
                    Issue(
                        code="EG301",
                        severity="error",
                        message=f"Missing required environment variable '{req_key}'",
                        file=parsed.source,
                        line=0,
                        column=0,
                        key=str(req_key),
                        rule="schema-required",
                    )
                )

    # dependentRequired (JSON Schema 2020-12) and dependencies (Draft-07 array form)
    dep_req = schema.get("dependentRequired", {})
    if isinstance(dep_req, dict):
        for trigger_key, needed_keys in dep_req.items():
            if trigger_key in values and isinstance(needed_keys, list):
                trigger_line = entry_map[trigger_key].line if trigger_key in entry_map else 0
                for needed in needed_keys:
                    if needed not in values:
                        issues.append(
                            Issue(
                                code="EG311",
                                severity="error",
                                message=f"Key '{trigger_key}' requires '{needed}' to also be set",
                                file=parsed.source,
                                line=trigger_line,
                                column=1,
                                key=str(needed),
                                rule="schema-dependent-required",
                            )
                        )

    additional_props = schema.get("additionalProperties", True)

    for key, raw_val in values.items():
        line = entry_map[key].line if key in entry_map else 0
        matched_any_schema = False

        if key in properties and isinstance(properties[key], dict):
            matched_any_schema = True
            issues.extend(
                _validate_value_against_schema(key, raw_val, properties[key], parsed.source, line)
            )

        for pat, pat_schema in pattern_properties.items():
            if isinstance(pat_schema, dict) and re.search(pat, key):
                matched_any_schema = True
                issues.extend(
                    _validate_value_against_schema(key, raw_val, pat_schema, parsed.source, line)
                )

        if not matched_any_schema:
            # Only flag keys present in the .env file itself when extra_env is merged
            if key in entry_map:
                if additional_props is False:
                    issues.append(
                        Issue(
                            code="EG312",
                            severity="error",
                            message=f"Unexpected environment variable '{key}' (additionalProperties is false)",
                            file=parsed.source,
                            line=line,
                            column=1,
                            key=key,
                            rule="schema-additional-properties",
                        )
                    )
                elif isinstance(additional_props, dict):
                    issues.extend(
                        _validate_value_against_schema(
                            key, raw_val, additional_props, parsed.source, line
                        )
                    )

    issues.sort(key=lambda item: (item.line, item.code, item.key or ""))
    return issues


def _infer_property_schema(key: str, value: str) -> Dict[str, Any]:
    """Infer a starter JSON Schema property definition from a sample key/value pair."""
    stripped = value.strip()
    upper_key = key.upper()

    if stripped.lower() in ("true", "false"):
        return {"type": "boolean"}
    if re.fullmatch(r"\d+", stripped):
        prop: Dict[str, Any] = {"type": "integer"}
        if "PORT" in upper_key and 1 <= int(stripped) <= 65535:
            prop["minimum"] = 1
            prop["maximum"] = 65535
        return prop
    if re.fullmatch(r"-?\d+\.\d+", stripped):
        return {"type": "number"}
    if "://" in stripped:
        parts = urlsplit(stripped)
        if parts.scheme and parts.netloc:
            return {"type": "string", "format": "uri"}
    if EMAIL_RE.match(stripped):
        return {"type": "string", "format": "email"}
    if stripped:
        return {"type": "string", "minLength": 1}
    return {"type": "string"}


def generate_schema_from_env(parsed: ParsedEnv, *, title: str = "Environment Configuration") -> Dict[str, Any]:
    """Generate a starter JSON Schema document from a parsed .env or .env.example file."""
    properties: Dict[str, Dict[str, Any]] = {}
    required: List[str] = []

    for entry in parsed.entries:
        if not entry.key:
            continue
        properties[entry.key] = _infer_property_schema(entry.key, entry.value)
        if entry.key not in required:
            required.append(entry.key)

    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": title,
        "type": "object",
        "additionalProperties": False,
        "required": required,
        "properties": properties,
    }
