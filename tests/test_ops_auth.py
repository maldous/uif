import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from uif.ops_auth import Auth, permitted

OPERATOR_SECRET = "fixture operator credential"
ADMIN_SECRET = "fixture administrator credential"
REPLACEMENT = "fixture replaced credential"


class AuthenticationTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name) / "auth"
        self.auth = Auth(self.directory, session_seconds=5)

    def test_role_session_expiry_logout_and_cross_process_rotation(self):
        self.assertIsNone(self.auth.login(OPERATOR_SECRET))
        self.auth.set_secret("operator", OPERATOR_SECRET)
        self.auth.set_secret("admin", ADMIN_SECRET)
        with self.assertRaises(ValueError):
            self.auth.set_secret("operator", ADMIN_SECRET)
        with patch("uif.ops_auth.time.monotonic", return_value=1000):
            token, session = self.auth.login(OPERATOR_SECRET)
            admin_token, admin = self.auth.login(ADMIN_SECRET)
            self.assertEqual(session.public["role"], "operator")
            self.assertTrue(admin.actor["human"])
            self.assertFalse(permitted(session.actor, "confirm_action"))
            self.assertTrue(permitted(admin.actor, "confirm_action"))
            self.auth.logout(admin_token)
            self.assertIsNone(self.auth.browser(admin_token))
            self.assertEqual(self.auth.browser(token), session)
        with patch("uif.ops_auth.time.monotonic", return_value=1005):
            self.assertIsNone(self.auth.browser(token))
        current, _ = self.auth.login(OPERATOR_SECRET)
        Auth(self.directory).set_secret("operator", REPLACEMENT)
        self.assertIsNone(self.auth.browser(current))
        self.assertIsNone(self.auth.login(OPERATOR_SECRET))
        self.assertIsNotNone(self.auth.login(REPLACEMENT))

    def test_token_persistence_exact_scope_rotation_revocation_and_expiry(self):
        with patch("uif.ops_auth.time.time", return_value=1000):
            token = self.auth.issue_token(
                "client", ["get_history", "events"], ttl_seconds=5
            )
            other = Auth(self.directory)
            actor = other.machine(token)
            self.assertEqual(actor["actor"], "machine:client")
            self.assertFalse(actor["human"])
            self.assertTrue(permitted(actor, "get_history"))
            self.assertFalse(permitted(actor, "get_history_detail"))
            self.assertFalse(permitted(actor, "confirm_action"))
            self.assertIsNone(other.browser(token))
            replacement = other.rotate_token(token)
            self.assertIsNone(self.auth.machine(token))
            self.assertEqual(self.auth.machine(replacement), actor)
        with patch("uif.ops_auth.time.time", return_value=1005):
            self.assertIsNone(self.auth.machine(replacement))
            self.assertIsNone(self.auth.rotate_token(replacement))
        self.assertTrue(self.auth.revoke_token(replacement))
        self.assertFalse(self.auth.revoke_token(replacement))
        with self.assertRaises(ValueError):
            self.auth.issue_token("client", ["confirm_action"], role="admin")
        with self.assertRaises(ValueError):
            self.auth.issue_token("client", ["get_configuration_summary"])

    def test_disk_holds_only_digests_and_rejects_insecure_custody(self):
        self.auth.set_secret("admin", ADMIN_SECRET)
        token = self.auth.issue_token("client", ["get_history"])
        state = self.directory / "credentials.sqlite3"
        self.assertEqual(state.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(ADMIN_SECRET.encode(), state.read_bytes())
        self.assertNotIn(token.encode(), state.read_bytes())
        connection = sqlite3.connect(state)
        self.addCleanup(connection.close)
        self.assertEqual(
            connection.execute(
                "SELECT length(salt), length(digest) FROM role_secrets"
            ).fetchone(),
            (16, 32),
        )
        state.chmod(0o644)
        with self.assertRaises(PermissionError):
            Auth(self.directory)
        alias = self.directory.parent / "alias"
        alias.symlink_to(self.directory, target_is_directory=True)
        with self.assertRaises(PermissionError):
            Auth(alias)
