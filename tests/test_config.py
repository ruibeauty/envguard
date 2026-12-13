"""Tests for envguard.config."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from envguard.cli import main
from envguard.config import _parse_minimal_toml, discover_config, load_config_file


class TestConfig(unittest.TestCase):
    def test_minimal_toml_fallback_parser(self) -> None:
        toml_text = """\
# Comment line
[project]
name = "demo"

[tool.envguard]
strict = true
check_order = false
entropy_threshold = 4.2
min_length = 20
format = "json"
ignore = [
  "EG009",
  "eg010", # inline comment
]
exclude = ["fixtures", "vendor"]
"""
        parsed = _parse_minimal_toml(toml_text)
        section = parsed["tool"]["envguard"]
        self.assertTrue(section["strict"])
        self.assertFalse(section["check_order"])
        self.assertAlmostEqual(section["entropy_threshold"], 4.2)
        self.assertEqual(section["min_length"], 20)
        self.assertEqual(section["format"], "json")
        self.assertEqual(section["ignore"], ["EG009", "eg010"])
        self.assertEqual(section["exclude"], ["fixtures", "vendor"])

    def test_discover_config_walks_upward_and_prefers_envguard_toml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            nested = root / "services" / "api"
            nested.mkdir(parents=True)
            (root / "pyproject.toml").write_text(
                '[tool.envguard]\nstrict = false\nignore = ["EG007"]\n',
                encoding="utf-8",
            )
            cfg_py, path_py = discover_config(nested)
            self.assertEqual(path_py, (root / "pyproject.toml").resolve())
            self.assertEqual(cfg_py.ignore, ["EG007"])

            (root / ".envguard.toml").write_text(
                'strict = true\nignore = ["EG009"]\nformat = "json"\n',
                encoding="utf-8",
            )
            cfg_eg, path_eg = discover_config(nested)
            self.assertEqual(path_eg, (root / ".envguard.toml").resolve())
            self.assertTrue(cfg_eg.strict)
            self.assertEqual(cfg_eg.ignore, ["EG009"])
            self.assertEqual(cfg_eg.format, "json")

    def test_cli_respects_explicit_config_and_no_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env_file = root / ".env"
            env_file.write_text("EMPTY_KEY=\n", encoding="utf-8")
            cfg_file = root / ".envguard.toml"
            cfg_file.write_text(
                'strict = true\nformat = "json"\nignore = ["EG009"]\n',
                encoding="utf-8",
            )

            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["lint", str(env_file), "--config", str(cfg_file)])
            self.assertEqual(code, 0)
            payload = json.loads(out.getvalue())
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["issues"], [])

            out2 = io.StringIO()
            with contextlib.redirect_stdout(out2):
                code2 = main(["lint", str(env_file), "--no-config", "--strict", "--format", "json"])
            self.assertEqual(code2, 1)
            self.assertEqual(json.loads(out2.getvalue())["issues"][0]["code"], "EG009")

    def test_invalid_format_raises_value_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_cfg = Path(tmp) / ".envguard.toml"
            bad_cfg.write_text('format = "xml"\n', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_config_file(bad_cfg)


if __name__ == "__main__":
    unittest.main()
