"""Tests for envguard.secrets."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from envguard.parser import parse_env_text
from envguard.secrets import mask_secret, scan_env, scan_paths


class TestSecrets(unittest.TestCase):
    def test_detects_known_provider_secrets_and_masks_output(self) -> None:
        # Assemble synthetic tokens dynamically so static repository scanners ignore test fixtures.
        fake_aws = "AKIA" + "0123456789ABCDEF"
        fake_gh = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
        fake_openai = "sk-" + "proj-" + "AbCdEfGhIjKlMnOpQrStUvWxYz123456"
        fake_anthropic = "sk-" + "ant-api03-" + "AbCdEfGhIjKlMnOpQrStUvWxYz123456"
        fake_db = "postgres://admin:" + "Sup3rS3cr3tPass!" + "@db.internal:5432/app"
        fake_high_entropy = "9fK2mP8xQ4vL7wR1zT6nB3cY5hJ0dS8u"

        env_text = "\n".join(
            [
                f"AWS_ACCESS_KEY_ID={fake_aws}",
                f"GITHUB_TOKEN={fake_gh}",
                f"OPENAI_API_KEY={fake_openai}",
                f"ANTHROPIC_API_KEY={fake_anthropic}",
                f"DATABASE_URL={fake_db}",
                f"JWT_SIGNING_SECRET={fake_high_entropy}",
            ]
        )

        issues = scan_env(parse_env_text(env_text, source=".env"))
        codes = [issue.code for issue in issues]

        self.assertIn("EG101", codes)
        self.assertIn("EG102", codes)
        self.assertIn("EG103", codes)
        self.assertIn("EG104", codes)
        self.assertIn("EG110", codes)
        self.assertIn("EG111", codes)
        # Ensure Anthropic key is not double-reported as OpenAI
        self.assertEqual(codes.count("EG103"), 1)
        self.assertEqual(codes.count("EG104"), 1)

        # Ensure full secret values are never printed unmasked in diagnostic messages
        for issue in issues:
            self.assertNotIn(fake_gh, issue.message)
            self.assertNotIn(fake_openai, issue.message)
            self.assertNotIn("Sup3rS3cr3tPass!", issue.message)

    def test_placeholders_and_inline_ignore_do_not_trigger(self) -> None:
        fake_gh = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
        env_text = "\n".join(
            [
                "OPENAI_API_KEY=your_openai_api_key_here",
                "DATABASE_URL=postgres://user:your_password_here@localhost:5432/app",
                "API_SECRET=<replace-me>",
                "APP_ENV=production",
                f"IGNORED_TOKEN={fake_gh} # envguard:ignore",
            ]
        )
        issues = scan_env(parse_env_text(env_text, source=".env.example"))
        self.assertEqual(issues, [])

    def test_scan_directory_skips_excluded_and_binary_files(self) -> None:
        fake_aws = "AKIA" + "9876543210FEDCBA"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config.py").write_text(f'KEY = "{fake_aws}"\n', encoding="utf-8")
            (root / "binary.dat").write_bytes(b"\x00\x01" + fake_aws.encode("ascii"))
            ignored_dir = root / "node_modules"
            ignored_dir.mkdir()
            (ignored_dir / "leak.js").write_text(f'const k = "{fake_aws}";\n', encoding="utf-8")

            issues = scan_paths([root])
            self.assertEqual(len(issues), 1)
            self.assertEqual(issues[0].code, "EG101")
            self.assertTrue(issues[0].file.endswith("config.py"))

    def test_mask_secret(self) -> None:
        self.assertEqual(mask_secret("abcdefghijkl"), "abcd****ijkl")
        self.assertEqual(mask_secret("short"), "*****")

    def test_detects_gitlab_pypi_npm_and_sendgrid_tokens(self) -> None:
        fake_gitlab = "glpat-" + "a1B2c3D4e5F6g7H8i9J0"
        fake_pypi = "pypi-" + "AgEIcHlwaS5vcmc" + "A" * 52
        fake_npm = "npm_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
        fake_sendgrid = "SG." + "A" * 22 + "." + "B" * 43

        env_text = "\n".join(
            [
                f"GITLAB_TOKEN={fake_gitlab}",
                f"PYPI_TOKEN={fake_pypi}",
                f"NPM_TOKEN={fake_npm}",
                f"SENDGRID_API_KEY={fake_sendgrid}",
            ]
        )
        issues = scan_env(parse_env_text(env_text, source=".env"))
        codes = {issue.code for issue in issues}
        self.assertEqual(codes, {"EG112", "EG113", "EG114", "EG115"})


if __name__ == "__main__":
    unittest.main()
