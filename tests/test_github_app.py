"""Synthetic GitHub App credential and publisher boundary tests."""

import base64
from copy import deepcopy
from datetime import datetime, timezone
import json
import subprocess
import unittest
from unittest.mock import patch
from uuid import uuid4

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from uif.github_app import GitHubApp
from uif.publisher import (
    GitHubPublisher,
    PublicationBlocked,
    PublicationUnavailable,
    PublicationUncertain,
    PublisherPolicy,
    TrustedCheck,
    _APP_GIT_HELPER,
)


PERMISSIONS = {"actions": "read", "checks": "read", "contents": "write", "metadata": "read", "pull_requests": "write"}


def decode_segment(segment):
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


class GitHubAppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.pem = cls.signing_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                serialization.NoEncryption())

    def setUp(self):
        slug = f"publisher-{uuid4().hex}"
        owner = f"owner-{uuid4().hex}"
        repository = f"{owner}/repo-{uuid4().hex}"
        self.metadata = {"app_id": 27, "installation_id": 38, "repository_id": 92,
                         "slug": slug, "owner": owner, "repository": repository}
        self.policy = PublisherPolicy(repository, 92, "develop", f"{slug}[bot]", (
            TrustedCheck("Synthetic security check", 12),
            TrustedCheck("Synthetic engineering check", 13, 46, ".github/workflows/verify.yml",
                         uuid4().hex + uuid4().hex[:8]),
        ))
        self.now = 1_900_000_000
        self.token = f"fixture_{uuid4().hex}"
        repo = {"full_name": repository, "id": 92, "owner": {"login": owner}}
        self.registration = {"id": 27, "slug": slug, "owner": {"login": owner}, "permissions": PERMISSIONS.copy()}
        self.installation = {"id": 38, "app_id": 27, "app_slug": slug, "account": {"login": owner},
                             "repository_selection": "selected", "suspended_at": None,
                             "permissions": PERMISSIONS.copy()}
        self.minted = {"token": self.token, "expires_at": self.iso(self.now + 3600),
                       "repositories": [repo], "repository_selection": "selected", "permissions": PERMISSIONS.copy()}
        self.repositories = {"total_count": 1, "repositories": [repo]}
        self.app = GitHubApp(self.metadata, self.pem, self.policy)

    @staticmethod
    def iso(timestamp):
        return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()

    def request(self, path, token, *, payload=None):
        if path == "/app":
            self.assertIsNone(payload)
            self.assertIn(".", token)
            return deepcopy(self.registration)
        if path == "/app/installations/38":
            self.assertIsNone(payload)
            self.assertIn(".", token)
            return deepcopy(self.installation)
        if path == "/app/installations/38/access_tokens":
            self.assertEqual(payload, {"repository_ids": [92], "permissions": PERMISSIONS})
            self.assertIn(".", token)
            return deepcopy(self.minted)
        if path == "/installation/repositories?per_page=2":
            self.assertIsNone(payload)
            self.assertEqual(token, self.minted["token"])
            return deepcopy(self.repositories)
        raise AssertionError("Unexpected credential request")

    def test_rs256_signature_and_exact_scope_are_verified_before_caching(self):
        with patch("uif.github_app.time.time", return_value=self.now), patch.object(
            self.app, "_request", side_effect=self.request,
        ) as request:
            self.assertEqual(self.app(), self.token)
            self.assertEqual(self.app(), self.token)
        self.assertEqual(request.call_count, 4)
        jwt = request.call_args_list[0].args[1]
        header, payload, signature = jwt.split(".")
        self.assertEqual(json.loads(decode_segment(header)), {"alg": "RS256", "typ": "JWT"})
        self.assertEqual(json.loads(decode_segment(payload)), {"iss": "27", "iat": self.now - 60, "exp": self.now + 540})
        self.signing_key.public_key().verify(decode_segment(signature), f"{header}.{payload}".encode(),
                                             padding.PKCS1v15(), hashes.SHA256())

    def test_near_expiry_renews_and_revocation_cannot_drop_latest_bearer(self):
        previous = self.token
        with patch("uif.github_app.time.time", return_value=self.now) as clock, patch.object(
            self.app, "_request", side_effect=self.request,
        ) as request:
            self.assertEqual(self.app(), previous)
            clock.return_value += 3500
            second = f"fixture_{uuid4().hex}"
            self.minted.update(token=second, expires_at=self.iso(clock.return_value + 3600))
            self.assertEqual(self.app(), second)
            self.app.invalidate(previous)
            self.assertEqual(self.app(), second)
            self.assertEqual(request.call_count, 8)
            self.app.invalidate(second)
            third = f"fixture_{uuid4().hex}"
            self.minted["token"] = third
            self.assertEqual(self.app(), third)
            self.assertEqual(request.call_count, 12)

    def test_scope_drift_fails_closed_before_any_token_is_returned(self):
        changes = (
            ("registration", "id", 28),
            ("registration", "owner", {"login": "other-owner"}),
            ("registration", "permissions", {**PERMISSIONS, "administration": "write"}),
            ("installation", "id", 91),
            ("installation", "repository_selection", "all"),
            ("installation", "suspended_at", "2026-01-01T00:00:00Z"),
            ("installation", "permissions", {**PERMISSIONS, "actions": "write"}),
            ("minted", "permissions", {**PERMISSIONS, "issues": "read"}),
            ("minted", "repositories", [{"id": 420, "full_name": self.metadata["repository"]}]),
            ("repositories", "total_count", 2),
            ("repositories", "repositories", [{"id": 420, "full_name": self.metadata["repository"]}]),
        )
        for target, key, value in changes:
            with self.subTest(target=target, key=key), patch.dict(getattr(self, target), {key: value}), patch(
                "uif.github_app.time.time", return_value=self.now,
            ), patch.object(self.app, "_request", side_effect=self.request):
                with self.assertRaises(PublicationBlocked) as denied:
                    self.app()
                self.assertNotIn(self.token, str(denied.exception))
                self.assertIsNone(self.app._cached)

    def test_malformed_or_expired_bearer_is_not_cached(self):
        for expiry in (None, "2030-01-01T00:00:00", self.iso(self.now - 1), self.iso(self.now + 7200)):
            with self.subTest(expiry=expiry), patch.dict(self.minted, {"expires_at": expiry}), patch(
                "uif.github_app.time.time", return_value=self.now,
            ), patch.object(self.app, "_request", side_effect=self.request):
                with self.assertRaises(PublicationUnavailable):
                    self.app()
                self.assertIsNone(self.app._cached)

    def test_wrong_enrollment_or_non_pem_is_rejected_before_request(self):
        for change in ({"slug": "other-app"}, {"repository_id": True}, {"repository": "different/repo"},
                       {"owner": "other-owner"}, {"extra": "unexpected"}):
            with self.subTest(change=change), self.assertRaises(PublicationBlocked):
                GitHubApp({**self.metadata, **change}, self.pem, self.policy)
        with self.assertRaisesRegex(PublicationBlocked, "signing key"):
            GitHubApp(self.metadata, b"synthetic-not-a-signing-key", self.policy)

    def test_https_post_fixes_authority_and_never_follows_redirect(self):
        with patch("uif.github_app.HTTPSConnection") as connection:
            response = connection.return_value.getresponse.return_value.__enter__.return_value
            response.status = 302
            with self.assertRaisesRegex(PublicationUnavailable, "HTTP 302") as failed:
                self.app._request("/app/installations/38/access_tokens", self.token, payload={"repository_ids": [92]})
            self.assertNotIn(self.token, str(failed.exception))
            connection.assert_called_once_with("api.github.com", timeout=15)
            connection.return_value.request.assert_called_once()
            args, kwargs = connection.return_value.request.call_args
            self.assertEqual(args, ("POST", "/app/installations/38/access_tokens"))
            self.assertEqual(json.loads(kwargs["body"]), {"repository_ids": [92]})
            self.assertEqual(kwargs["headers"]["Authorization"], f"Bearer {self.token}")
            response.read.assert_not_called()

    def test_publisher_reauthenticates_after_401_without_resubmitting_mutation(self):
        publisher = GitHubPublisher(self.policy, gh="/bin/true", token=self.app)
        with patch("uif.github_app.time.time", return_value=self.now), patch.object(
            self.app, "_request", side_effect=self.request,
        ) as broker, patch("uif.publisher.subprocess.run") as command:
            command.return_value = subprocess.CompletedProcess([], 1, "", "gh: secret body (HTTP 401)")
            with self.assertRaises(PublicationUncertain):
                publisher._api(f"repos/{self.policy.repository}/pulls", method="POST", payload={"body": "fixture"})
            command.assert_called_once()
            self.assertIsNone(self.app._cached)
            self.assertNotIn("GH_TOKEN", publisher._environment(authenticated=False))
            self.assertEqual(broker.call_count, 4)
            self.minted["token"] = f"new_{uuid4().hex}"
            command.return_value = subprocess.CompletedProcess([], 0, "{}", "")
            publisher._api(f"repos/{self.policy.repository}")
            args, kwargs = command.call_args
            self.assertEqual(kwargs["env"]["GH_TOKEN"], self.minted["token"])
            self.assertFalse(any(self.minted["token"] in arg for arg in args[0]))
            self.assertEqual(broker.call_count, 8)

    def test_native_git_uses_verified_bearer_as_password_without_falling_back(self):
        with patch("uif.github_app.time.time", return_value=self.now), patch.object(
            self.app, "_request", side_effect=self.request,
        ):
            publisher = GitHubPublisher(self.policy, gh="/bin/true", token=self.app)
            command = [publisher._git, "-c", "credential.helper=", "-c", f"credential.helper={_APP_GIT_HELPER}",
                       "credential", "fill"]
            result = subprocess.run(command, input="protocol=https\nhost=github.com\n\n", text=True,
                                    capture_output=True, check=True, env=publisher._environment(authenticated=True),
                                    cwd="/")
            self.assertIn("username=x-access-token", result.stdout.splitlines())
            self.assertIn(f"password={self.token}", result.stdout.splitlines())
            self.assertNotIn(self.token, " ".join(command))


if __name__ == "__main__":
    unittest.main()
