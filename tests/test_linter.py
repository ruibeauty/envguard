"""Tests for envguard.linter."""

from __future__ import annotations

import unittest

from envguard.linter import lint_env
from envguard.parser import parse_env_text


class TestLinter(unittest.TestCase):
    def test_clean_env_passes(self) -> None:
        text = """\
# Clean configuration
APP_ENV=production
APP_PORT=8080
BASE_URL="https://example.com"
CALLBACK_URL="${BASE_URL}/callback"
"""
        issues = lint_env(parse_env_text(text, source=".env"), check_order=True)
        self.assertEqual(issues, [])

    def test_detects_duplicate_case_spaces_empty_and_unresolved_ref(self) -> None:
        text = """\
APP_PORT = 8080
APP_PORT=9090
lower_key=hello world
EMPTY_KEY=
TRAILING=value   
BAD_REF=${MISSING_VAR}
"""
        issues = lint_env(parse_env_text(text, source=".env"))
        codes = {issue.code for issue in issues}
        self.assertIn("EG005", codes)  # duplicate key
        self.assertIn("EG006", codes)  # spaces around =
        self.assertIn("EG007", codes)  # non-UPPER_SNAKE_CASE
        self.assertIn("EG008", codes)  # unquoted spaces
        self.assertIn("EG009", codes)  # empty value
        self.assertIn("EG010", codes)  # trailing whitespace
        self.assertIn("EG011", codes)  # unresolved interpolation

    def test_check_order_and_ignore_codes(self) -> None:
        text = "Z_KEY=1\nA_KEY=2\nEMPTY=\n"
        issues = lint_env(
            parse_env_text(text, source=".env"),
            check_order=True,
            ignore_codes=["EG009"],
        )
        codes = [issue.code for issue in issues]
        self.assertEqual(codes, ["EG012"])

    def test_inline_ignore_marker(self) -> None:
        text = "lower_key=   # envguard:ignore\n"
        issues = lint_env(parse_env_text(text, source=".env"))
        self.assertEqual(issues, [])


if __name__ == "__main__":
    unittest.main()
