"""End-to-end CLI tests for envguard."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from envguard.cli import main


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = main(argv)
    return code, stdout.getvalue(), stderr.getvalue()


class TestCLI(unittest.TestCase):
    def test_lint_json_and_github_formats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text("APP_PORT=8080\nAPP_PORT=9090\n", encoding="utf-8")

            code, out, _ = _run_cli(["lint", str(env_file), "--format", "json"])
            self.assertEqual(code, 1)
            payload = json.loads(out)
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["issues"][0]["code"], "EG005")

            code_gh, out_gh, _ = _run_cli(["lint", str(env_file), "--format", "github"])
            self.assertEqual(code_gh, 1)
            self.assertIn("::error ", out_gh)
            self.assertIn("title=EG005", out_gh)

    def test_sync_write_and_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            example_file = Path(tmp) / ".env.example"
            env_file.write_text("PORT=8080\nSECRET_KEY=my_super_secret_val\n", encoding="utf-8")

            code_before, _, _ = _run_cli(["sync", str(env_file), str(example_file), "--check"])
            self.assertEqual(code_before, 1)

            code_write, _, _ = _run_cli(["sync", str(env_file), str(example_file), "--write"])
            self.assertEqual(code_write, 0)
            self.assertTrue(example_file.exists())
            self.assertNotIn("my_super_secret_val", example_file.read_text(encoding="utf-8"))

            code_after, _, _ = _run_cli(["sync", str(env_file), str(example_file), "--check"])
            self.assertEqual(code_after, 0)

    def test_init_schema_validate_and_check_workflow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env_file = root / ".env"
            example_file = root / ".env.example"
            schema_file = root / "env.schema.json"

            env_file.write_text("APP_ENV=production\nPORT=8080\n", encoding="utf-8")
            example_file.write_text("APP_ENV=development\nPORT=8080\n", encoding="utf-8")

            code_init, _, _ = _run_cli(["init-schema", str(env_file), "-o", str(schema_file)])
            self.assertEqual(code_init, 0)

            code_val, out_val, _ = _run_cli(
                ["validate", str(env_file), str(schema_file), "--format", "json"]
            )
            self.assertEqual(code_val, 0)
            self.assertTrue(json.loads(out_val)["ok"])

            code_check, out_check, _ = _run_cli(["check", str(env_file), "--no-color"])
            self.assertEqual(code_check, 0)
            self.assertIn("OK:", out_check)

    def test_missing_file_returns_exit_code_2(self) -> None:
        code, _, err = _run_cli(["lint", "/nonexistent/path/.env"])
        self.assertEqual(code, 2)
        self.assertIn("Error:", err)

    def test_sarif_output_format(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text("APP_PORT=8080\nAPP_PORT=9090\n", encoding="utf-8")

            code, out, _ = _run_cli(["lint", str(env_file), "--format", "sarif"])
            self.assertEqual(code, 1)
            sarif = json.loads(out)
            self.assertEqual(sarif["version"], "2.1.0")
            self.assertEqual(sarif["runs"][0]["tool"]["driver"]["name"], "envguard")
            rules = sarif["runs"][0]["tool"]["driver"]["rules"]
            results = sarif["runs"][0]["results"]
            self.assertEqual(len(rules), 1)
            self.assertEqual(rules[0]["id"], "EG005")
            self.assertEqual(len(results), 1)
            self.assertEqual(results[0]["ruleId"], "EG005")
            self.assertEqual(results[0]["level"], "error")
            self.assertEqual(
                results[0]["locations"][0]["physicalLocation"]["region"]["startLine"], 2
            )

    def test_examples_directory_passes_check(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        example_env = repo_root / "examples" / ".env.example"
        example_schema = repo_root / "examples" / "env.schema.json"
        example_cfg = repo_root / "examples" / ".envguard.toml"
        code, out, _ = _run_cli(
            [
                "check",
                str(example_env),
                "--schema",
                str(example_schema),
                "--config",
                str(example_cfg),
                "--format",
                "json",
            ]
        )
        self.assertEqual(code, 0, msg=out)
        self.assertTrue(json.loads(out)["ok"])


if __name__ == "__main__":
    unittest.main()
