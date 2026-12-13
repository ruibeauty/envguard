"""Zero-dependency configuration loader for .envguard.toml and pyproject.toml."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Tuple

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover - exercised on Python 3.9/3.10
    tomllib = None  # type: ignore[assignment]


CONFIG_FILENAMES = (".envguard.toml", "pyproject.toml")


@dataclass
class EnvGuardConfig:
    """Project-level defaults loaded from .envguard.toml or [tool.envguard]."""

    source: Optional[str] = None
    ignore: List[str] = field(default_factory=list)
    exclude: List[str] = field(default_factory=list)
    strict: Optional[bool] = None
    check_order: Optional[bool] = None
    entropy_threshold: Optional[float] = None
    min_length: Optional[int] = None
    format: Optional[str] = None
    example: Optional[str] = None
    schema: Optional[str] = None


def _strip_toml_comment(line: str) -> str:
    """Strip inline '#' comment outside quotes."""
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(line):
        if in_double and escaped:
            escaped = False
            continue
        if in_double and ch == "\\":
            escaped = True
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "'" and not in_double:
            in_single = not in_single
        elif ch == "#" and not in_single and not in_double:
            return line[:idx]
    return line


def _parse_toml_scalar_or_list(raw: str) -> Any:
    """Parse basic TOML values (strings, bools, ints, floats, string arrays) for Python 3.9/3.10."""
    val = raw.strip()
    if val == "true":
        return True
    if val == "false":
        return False
    if re.fullmatch(r"[+-]?\d+", val):
        return int(val)
    if re.fullmatch(r"[+-]?\d+\.\d+", val):
        return float(val)
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        return ast.literal_eval(val)
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        # Replace TOML booleans inside arrays before literal_eval
        py_expr = re.sub(r"\btrue\b", "True", val)
        py_expr = re.sub(r"\bfalse\b", "False", py_expr)
        parsed = ast.literal_eval(py_expr)
        if isinstance(parsed, list):
            return parsed
    raise ValueError(f"Unsupported TOML value syntax: {raw!r}")


def _parse_minimal_toml(text: str) -> Dict[str, Any]:
    """Minimal zero-dependency TOML parser fallback for Python 3.9/3.10."""
    root: Dict[str, Any] = {}
    current: Dict[str, Any] = root
    lines = text.splitlines()
    idx = 0
    total = len(lines)

    while idx < total:
        clean = _strip_toml_comment(lines[idx]).strip()
        idx += 1
        if not clean:
            continue

        if clean.startswith("[[") and clean.endswith("]]"):
            # Skip array-of-tables sections unrelated to [tool.envguard]
            current = {}
            continue

        if clean.startswith("[") and clean.endswith("]"):
            table_path = [part.strip().strip('"').strip("'") for part in clean[1:-1].split(".")]
            target = root
            for part in table_path:
                nxt = target.get(part)
                if not isinstance(nxt, dict):
                    nxt = {}
                    target[part] = nxt
                target = nxt
            current = target
            continue

        if "=" not in clean:
            continue

        key_raw, val_raw = clean.split("=", 1)
        key = key_raw.strip().strip('"').strip("'")
        val_buf = val_raw.strip()

        # Support multiline arrays like ignore = [\n  "EG009",\n]
        while val_buf.startswith("[") and not val_buf.endswith("]") and idx < total:
            val_buf += " " + _strip_toml_comment(lines[idx]).strip()
            idx += 1

        try:
            current[key] = _parse_toml_scalar_or_list(val_buf)
        except (ValueError, SyntaxError):
            # Ignore complex unrelated TOML constructs in pyproject.toml
            continue

    return root


def parse_toml_text(text: str) -> Dict[str, Any]:
    """Parse TOML text using stdlib tomllib (3.11+) or built-in fallback (3.9/3.10)."""
    if tomllib is not None:
        data = tomllib.loads(text)
        return dict(data)
    return _parse_minimal_toml(text)


def _as_str_list(value: Any, field_name: str) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    raise ValueError(f"Config '{field_name}' must be a list of strings")


def _extract_section(data: Mapping[str, Any], is_pyproject: bool) -> Optional[Mapping[str, Any]]:
    if is_pyproject:
        tool = data.get("tool")
        if isinstance(tool, Mapping) and isinstance(tool.get("envguard"), Mapping):
            return tool["envguard"]
        return None
    if isinstance(data.get("envguard"), Mapping):
        return data["envguard"]
    return data


def _build_config(section: Mapping[str, Any], source: str) -> EnvGuardConfig:
    cfg = EnvGuardConfig(source=source)
    if "ignore" in section:
        cfg.ignore = [code.upper() for code in _as_str_list(section["ignore"], "ignore")]
    if "exclude" in section:
        cfg.exclude = _as_str_list(section["exclude"], "exclude")
    if "strict" in section:
        cfg.strict = bool(section["strict"])
    if "check_order" in section:
        cfg.check_order = bool(section["check_order"])
    if "entropy_threshold" in section:
        cfg.entropy_threshold = float(section["entropy_threshold"])
    if "min_length" in section:
        cfg.min_length = int(section["min_length"])
    if "format" in section:
        fmt = str(section["format"]).strip().lower()
        if fmt not in ("text", "json", "github", "sarif"):
            raise ValueError(f"Invalid config format {fmt!r}; expected text, json, github, or sarif")
        cfg.format = fmt
    base_dir = Path(source).parent
    if "example" in section and section["example"] is not None:
        raw_example = Path(str(section["example"]))
        cfg.example = str(raw_example if raw_example.is_absolute() else (base_dir / raw_example))
    if "schema" in section and section["schema"] is not None:
        raw_schema = Path(str(section["schema"]))
        cfg.schema = str(raw_schema if raw_schema.is_absolute() else (base_dir / raw_schema))
    return cfg


def load_config_file(path: str | Path) -> EnvGuardConfig:
    """Load configuration from an explicit .envguard.toml or pyproject.toml path."""
    cfg_path = Path(path)
    if not cfg_path.exists():
        raise FileNotFoundError(f"Config file not found: {cfg_path}")
    data = parse_toml_text(cfg_path.read_text(encoding="utf-8"))
    is_pyproject = cfg_path.name == "pyproject.toml"
    section = _extract_section(data, is_pyproject=is_pyproject)
    if section is None:
        return EnvGuardConfig(source=str(cfg_path))
    return _build_config(section, source=str(cfg_path))


def discover_config(start_dir: Optional[str | Path] = None) -> Tuple[EnvGuardConfig, Optional[Path]]:
    """Search upward from start_dir for .envguard.toml or pyproject.toml with [tool.envguard]."""
    current = Path(start_dir or Path.cwd()).resolve()
    if current.is_file():
        current = current.parent

    for directory in (current, *current.parents):
        envguard_toml = directory / ".envguard.toml"
        if envguard_toml.is_file():
            return load_config_file(envguard_toml), envguard_toml

        pyproject = directory / "pyproject.toml"
        if pyproject.is_file():
            data = parse_toml_text(pyproject.read_text(encoding="utf-8"))
            section = _extract_section(data, is_pyproject=True)
            if section is not None:
                return _build_config(section, source=str(pyproject)), pyproject

    return EnvGuardConfig(), None
