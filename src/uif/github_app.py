"""Mint and verify the narrowly scoped installation credential used by UIF."""

from __future__ import annotations

import base64
from datetime import datetime
from http.client import HTTPException, HTTPSConnection
import json
import re
from threading import Lock
import time

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from .publisher import PublicationBlocked, PublicationUnavailable, PublisherPolicy


_PERMISSIONS = {
    "actions": "read",
    "checks": "read",
    "contents": "write",
    "metadata": "read",
    "pull_requests": "write",
}
_FIELDS = {"app_id", "installation_id", "repository_id", "slug", "owner", "repository"}
_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_BEARER = re.compile(r"[A-Za-z0-9_.-]{20,4096}")
_RESPONSE_LIMIT = 1024 * 1024
_RENEW_BEFORE_SECONDS = 120


def _base64url(data: bytes) -> bytes:
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def _segment(fields: dict) -> bytes:
    return _base64url(json.dumps(fields, separators=(",", ":")).encode("utf-8"))


class GitHubApp:
    """Keep short-lived credentials in memory and return only verified bearers."""

    def __init__(self, metadata: dict, pem: bytes, policy: PublisherPolicy) -> None:
        if not isinstance(metadata, dict) or metadata.keys() != _FIELDS:
            raise PublicationBlocked("Invalid GitHub App metadata fields")
        if any(type(metadata[field]) is not int or metadata[field] <= 0
               for field in ("app_id", "installation_id", "repository_id")):
            raise PublicationBlocked("Invalid GitHub App identity numbers")
        owner, _ = policy.repository.split("/", 1)
        slug = metadata["slug"]
        if (not isinstance(slug, str) or _SLUG.fullmatch(slug) is None
                or f"{slug}[bot]" != policy.actor or metadata["owner"] != owner
                or metadata["repository"] != policy.repository
                or metadata["repository_id"] != policy.repository_id):
            raise PublicationBlocked("GitHub App metadata does not match the enrolled publisher")
        try:
            key = serialization.load_pem_private_key(pem, password=None)
        except (TypeError, ValueError, UnsupportedAlgorithm):
            raise PublicationBlocked("Invalid GitHub App signing key") from None
        if not isinstance(key, rsa.RSAPrivateKey) or key.key_size < 2048:
            raise PublicationBlocked("GitHub App requires an RSA signing key of at least 2048 bits")
        self.policy = policy
        self._key = key
        self._metadata = metadata.copy()
        self._cached: tuple[str, float, float] | None = None
        self._lock = Lock()

    def _jwt(self) -> str:
        now = int(time.time())
        header = _segment({"alg": "RS256", "typ": "JWT"})
        claims = _segment({"iss": str(self._metadata["app_id"]), "iat": now - 60, "exp": now + 540})
        signed = b".".join((header, claims))
        signature = self._key.sign(signed, padding.PKCS1v15(), hashes.SHA256())
        return b".".join((signed, _base64url(signature))).decode("ascii")

    def _request(self, path: str, bearer: str, *, payload: dict | None = None) -> dict:
        # Use TLS directly against a fixed authority. Never follow redirects with a credential.
        connection = HTTPSConnection("api.github.com", timeout=15)
        headers = {"Authorization": f"Bearer {bearer}", "Accept": "application/vnd.github+json",
                   "User-Agent": "uif-publisher", "X-GitHub-Api-Version": "2022-11-28"}
        method, expected_status, body = "GET", 200, None
        if payload is not None:
            method, expected_status, body = "POST", 201, json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            connection.request(method, path, body=body, headers=headers)
            with connection.getresponse() as response:
                if response.status != expected_status:
                    raise PublicationUnavailable(f"GitHub App authentication request failed (HTTP {response.status})")
                data = response.read(_RESPONSE_LIMIT + 1)
            if len(data) > _RESPONSE_LIMIT:
                raise PublicationUnavailable("GitHub App authentication response exceeded its limit")
            result = json.loads(data)
        except (OSError, HTTPException, ValueError):
            raise PublicationUnavailable("GitHub App authentication request or response was unavailable") from None
        finally:
            connection.close()
        if not isinstance(result, dict):
            raise PublicationUnavailable("GitHub App authentication response was invalid")
        return result

    def _verify_app(self, jwt: str) -> None:
        registration = self._request("/app", jwt)
        owner = registration.get("owner")
        if (registration.get("id") != self._metadata["app_id"] or registration.get("slug") != self._metadata["slug"]
                or not isinstance(owner, dict) or owner.get("login") != self._metadata["owner"]
                or registration.get("permissions") != _PERMISSIONS):
            raise PublicationBlocked("GitHub App registration identity or grants changed")

    def _verify_installation(self, jwt: str) -> str:
        path = f"/app/installations/{self._metadata['installation_id']}"
        installation = self._request(path, jwt)
        account = installation.get("account")
        if (installation.get("id") != self._metadata["installation_id"]
                or installation.get("app_id") != self._metadata["app_id"]
                or installation.get("app_slug") != self._metadata["slug"]
                or not isinstance(account, dict) or account.get("login") != self._metadata["owner"]
                or installation.get("repository_selection") != "selected"
                or "suspended_at" not in installation or installation["suspended_at"] is not None
                or installation.get("permissions") != _PERMISSIONS):
            raise PublicationBlocked("GitHub App installation identity, grants or status changed")
        return path

    def _verify_repositories(self, repositories: object) -> None:
        if not isinstance(repositories, list) or len(repositories) != 1 or not isinstance(repositories[0], dict):
            raise PublicationBlocked("GitHub App token was not restricted to one repository")
        actual = repositories[0]
        owner = actual.get("owner")
        if (actual.get("id") != self._metadata["repository_id"]
                or actual.get("full_name") != self._metadata["repository"]
                or not isinstance(owner, dict) or owner.get("login") != self._metadata["owner"]):
            raise PublicationBlocked("GitHub App token points to a different repository")

    def _renew(self) -> tuple[str, float, float]:
        jwt = self._jwt()
        self._verify_app(jwt)
        path = self._verify_installation(jwt)
        minted = self._request(f"{path}/access_tokens", jwt, payload={
            "repository_ids": [self._metadata["repository_id"]], "permissions": dict(_PERMISSIONS),
        })
        token, expires = minted.get("token"), minted.get("expires_at")
        if (not isinstance(token, str) or _BEARER.fullmatch(token) is None
                or minted.get("permissions") != _PERMISSIONS or minted.get("repository_selection") != "selected"):
            raise PublicationBlocked("GitHub App token has invalid scope or permissions")
        try:
            parsed = datetime.fromisoformat(expires)
            if parsed.tzinfo is None:
                raise ValueError("Missing timezone")
            expiry = parsed.timestamp()
        except (TypeError, ValueError, OverflowError):
            raise PublicationUnavailable("GitHub App token expiry could not be verified") from None
        now = time.time()
        if not _RENEW_BEFORE_SECONDS < expiry - now <= 3660:
            raise PublicationUnavailable("GitHub App token lifetime is outside the expected window")
        if "repositories" in minted:
            self._verify_repositories(minted["repositories"])
        verified = self._request("/installation/repositories?per_page=2", token)
        if type(verified.get("total_count")) is not int or verified["total_count"] != 1:
            raise PublicationBlocked("GitHub App token has access to an unexpected repository count")
        self._verify_repositories(verified.get("repositories"))
        if expiry <= time.time() + _RENEW_BEFORE_SECONDS:
            raise PublicationUnavailable("GitHub App token expired during scope verification")
        monotonic_expiry = time.monotonic() + max(0, expiry - time.time())
        return token, expiry, monotonic_expiry

    def __call__(self) -> str:
        with self._lock:
            if self._cached is not None:
                token, expires, monotonic_expiry = self._cached
                if (expires > time.time() + _RENEW_BEFORE_SECONDS
                        and monotonic_expiry > time.monotonic() + _RENEW_BEFORE_SECONDS):
                    return token
            self._cached = None
            self._cached = self._renew()
            return self._cached[0]

    def invalidate(self, token: str) -> None:
        """Drop a rejected bearer without discarding a concurrent renewal."""
        with self._lock:
            if self._cached is not None and self._cached[0] == token:
                self._cached = None
