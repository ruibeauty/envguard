"""Tests for envguard.parser."""

from __future__ import annotations

import unittest

from envguard.parser import parse_env_text


class TestParser(unittest.TestCase):
    def test_basic_entries_comments_and_quotes(self) -> None:
        text = """\
# Database settings
DB_HOST=localhost
DB_PORT=5432 # inline comment
export APP_NAME="Env Guard\\nCLI"
LITERAL='$NOT_EXPANDED'
EMPTY_QUOTED=""
"""
        parsed = parse_env_text(text, source=".env")
        self.assertEqual(parsed.syntax_issues, [])
        data = parsed.to_dict()
        self.assertEqual(data["DB_HOST"], "localhost")
        self.assertEqual(data["DB_PORT"], "5432")
        self.assertEqual(data["APP_NAME"], "Env Guard\nCLI")
        self.assertEqual(data["LITERAL"], "$NOT_EXPANDED")
        self.assertEqual(data["EMPTY_QUOTED"], "")
        self.assertTrue(parsed.entry_map()["APP_NAME"].exported)
        self.assertEqual(parsed.entry_map()["LITERAL"].references, [])

    def test_multiline_quoted_value(self) -> None:
        text = 'MULTILINE="line1\nline2\nline3"\nNEXT=ok\n'
        parsed = parse_env_text(text)
        self.assertEqual(parsed.syntax_issues, [])
        self.assertEqual(parsed.to_dict()["MULTILINE"], "line1\nline2\nline3")
        self.assertEqual(parsed.entry_map()["MULTILINE"].line, 1)
        self.assertEqual(parsed.entry_map()["MULTILINE"].end_line, 3)
        self.assertEqual(parsed.entry_map()["NEXT"].line, 4)

    def test_interpolation_references(self) -> None:
        text = 'HOST=localhost\nURL="http://${HOST}:$PORT/api"\n'
        parsed = parse_env_text(text)
        self.assertEqual(parsed.entry_map()["URL"].references, ["HOST", "PORT"])

    def test_bom_and_syntax_errors(self) -> None:
        text = "\ufeffBROKEN_LINE\n123BAD=val\nUNCLOSED=\"abc\n"
        parsed = parse_env_text(text, source="bad.env")
        codes = [issue.code for issue in parsed.syntax_issues]
        self.assertIn("EG001", codes)
        self.assertIn("EG002", codes)
        self.assertIn("EG003", codes)

    def test_trailing_after_closing_quote(self) -> None:
        text = 'FOO="bar" extra\n'
        parsed = parse_env_text(text, source="bad.env")
        codes = [issue.code for issue in parsed.syntax_issues]
        self.assertEqual(codes, ["EG004"])


if __name__ == "__main__":
    unittest.main()
