"""Tests for envguard.diff."""

from __future__ import annotations

import unittest

from envguard.diff import diff_env, sync_example_text
from envguard.parser import parse_env_text


class TestDiffAndSync(unittest.TestCase):
    def test_diff_detects_missing_extra_and_placeholders(self) -> None:
        env = parse_env_text(
            "APP_ENV=development\nAPI_KEY=your_api_key_here\nEXTRA_FLAG=1\n",
            source=".env",
        )
        example = parse_env_text(
            "APP_ENV=development\nAPI_KEY=your_api_key_here\nREQUIRED_URL=https://example.com\n",
            source=".env.example",
        )
        result = diff_env(env, example, check_placeholders=True)
        self.assertFalse(result.is_synced)
        self.assertEqual(result.missing_in_env, ["REQUIRED_URL"])
        self.assertEqual(result.extra_in_env, ["EXTRA_FLAG"])
        self.assertEqual(result.unchanged_placeholders, ["API_KEY"])
        codes = {issue.code for issue in result.issues}
        self.assertEqual(codes, {"EG201", "EG202", "EG203"})

    def test_sync_redacts_secrets_and_preserves_safe_defaults(self) -> None:
        synthetic_pwd = "Real" + "Secret123"
        env = parse_env_text(
            f"""\
# Server settings
PORT=8080
DEBUG=true

# Credentials
DATABASE_URL=postgres://admin:{synthetic_pwd}@db.local:5432/prod
API_SECRET=super_sensitive_secret_value
""",
            source=".env",
        )
        synced = sync_example_text(env)
        self.assertIn("# Server settings", synced)
        self.assertIn("PORT=8080", synced)
        self.assertIn("DEBUG=true", synced)
        self.assertIn("DATABASE_URL=postgres://admin:your_password_here@db.local:5432/prod", synced)
        self.assertIn("API_SECRET=your_api_secret_here", synced)
        self.assertNotIn("RealSecret123", synced)
        self.assertNotIn("super_sensitive_secret_value", synced)

    def test_sync_preserve_existing_and_prune(self) -> None:
        env = parse_env_text("PORT=8080\nNEW_TOKEN=abc123\n", source=".env")
        existing = parse_env_text(
            "# Custom header\nPORT=3000\nOLD_KEY=legacy\n",
            source=".env.example",
        )
        synced_keep = sync_example_text(env, existing, preserve_existing=True, prune=False)
        self.assertIn("# Custom header", synced_keep)
        self.assertIn("PORT=3000", synced_keep)
        self.assertIn("OLD_KEY=legacy", synced_keep)
        self.assertIn("NEW_TOKEN=your_new_token_here", synced_keep)

        synced_prune = sync_example_text(env, existing, preserve_existing=True, prune=True)
        self.assertNotIn("OLD_KEY=legacy", synced_prune)
        self.assertIn("NEW_TOKEN=your_new_token_here", synced_prune)

    def test_sync_placeholder_styles(self) -> None:
        env = parse_env_text("API_KEY=secret123\n", source=".env")
        self.assertEqual(
            sync_example_text(env, placeholder_style="empty", redact_all=True),
            "API_KEY=\n",
        )


if __name__ == "__main__":
    unittest.main()
