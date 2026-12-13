"""Tests for envguard.schema."""

from __future__ import annotations

import unittest

from envguard.parser import parse_env_text
from envguard.schema import generate_schema_from_env, validate_env_against_schema


class TestSchemaValidation(unittest.TestCase):
    def test_valid_env_passes_rich_schema(self) -> None:
        schema = {
            "type": "object",
            "additionalProperties": False,
            "required": ["APP_ENV", "PORT", "DEBUG", "API_URL", "ADMIN_EMAIL", "ALLOWED_HOSTS"],
            "properties": {
                "APP_ENV": {"type": "string", "enum": ["development", "staging", "production"]},
                "PORT": {"type": "integer", "minimum": 1, "maximum": 65535, "format": "port"},
                "DEBUG": {"type": "boolean"},
                "RATE_LIMIT": {"type": "number", "exclusiveMinimum": 0},
                "API_URL": {"type": "string", "format": "uri"},
                "ADMIN_EMAIL": {"type": "string", "format": "email"},
                "BIND_IP": {"type": "string", "format": "ipv4"},
                "REQUEST_ID": {"type": "string", "format": "uuid"},
                "ALLOWED_HOSTS": {
                    "type": "array",
                    "minItems": 1,
                    "uniqueItems": True,
                    "items": {"type": "string", "format": "hostname"},
                },
                "OPTIONAL_INT": {"type": ["integer", "null"]},
            },
        }
        env = parse_env_text(
            """\
APP_ENV=production
PORT=8080
DEBUG=false
RATE_LIMIT=2.5
API_URL=https://api.example.com/v1
ADMIN_EMAIL=ops@example.com
BIND_IP=127.0.0.1
REQUEST_ID=550e8400-e29b-41d4-a716-446655440000
ALLOWED_HOSTS=example.com,api.example.com
OPTIONAL_INT=
""",
            source=".env",
        )
        issues = validate_env_against_schema(env, schema)
        self.assertEqual(issues, [])

    def test_schema_catches_all_violation_types(self) -> None:
        schema = {
            "type": "object",
            "additionalProperties": False,
            "required": ["REQUIRED_KEY"],
            "dependentRequired": {"SMTP_HOST": ["SMTP_USER"]},
            "properties": {
                "REQUIRED_KEY": {"type": "string"},
                "PORT": {"type": "integer", "minimum": 1024, "maximum": 65535},
                "MODE": {"type": "string", "enum": ["dev", "prod"]},
                "TAG": {"type": "string", "pattern": "^v\\d+\\.\\d+$", "minLength": 4},
                "EMAIL": {"type": "string", "format": "email"},
                "SMTP_HOST": {"type": "string"},
                "SMTP_USER": {"type": "string"},
            },
        }
        env = parse_env_text(
            """\
PORT=80
MODE=qa
TAG=v1
EMAIL=not-an-email
SMTP_HOST=smtp.example.com
UNEXPECTED_KEY=1
""",
            source=".env",
        )
        issues = validate_env_against_schema(env, schema)
        codes = {issue.code for issue in issues}
        self.assertIn("EG301", codes)  # missing required
        self.assertIn("EG304", codes)  # enum mismatch
        self.assertIn("EG305", codes)  # minLength
        self.assertIn("EG306", codes)  # pattern mismatch
        self.assertIn("EG307", codes)  # minimum
        self.assertIn("EG309", codes)  # format
        self.assertIn("EG311", codes)  # dependentRequired
        self.assertIn("EG312", codes)  # additionalProperties

    def test_generate_schema_from_env_round_trip(self) -> None:
        env = parse_env_text(
            """\
APP_PORT=8080
DEBUG=true
API_URL=https://api.example.com
SUPPORT_EMAIL=help@example.com
RATIO=0.75
""",
            source=".env.example",
        )
        generated = generate_schema_from_env(env)
        self.assertEqual(generated["properties"]["APP_PORT"]["type"], "integer")
        self.assertEqual(generated["properties"]["DEBUG"]["type"], "boolean")
        self.assertEqual(generated["properties"]["API_URL"]["format"], "uri")
        self.assertEqual(generated["properties"]["SUPPORT_EMAIL"]["format"], "email")
        self.assertEqual(generated["properties"]["RATIO"]["type"], "number")
        self.assertEqual(validate_env_against_schema(env, generated), [])


if __name__ == "__main__":
    unittest.main()
