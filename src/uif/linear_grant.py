"""The Linear app writer uses a rotating authorization-code grant, never a human fallback."""

import fcntl
import json
import os
import re
import stat
import tempfile
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.client import HTTPSConnection
from pathlib import Path
from threading import Lock
from urllib.parse import urlencode
from uuid import UUID

from .tracker import LinearClient, LinearError, LinearUnauthorized

_SCOPES = {"read", "issues:create", "comments:create"}
_IDENTITY = {"viewer_id", "workspace_id", "team_id"}
_FIELDS = {
    "schema",
    "actor",
    "client_id",
    "redirect_uri",
    "scope",
    "token_type",
    "access_token",
    "refresh_token",
    "expires_at",
}
_MARGIN = timedelta(minutes=5)
# Linear allows recovery of a lost refresh reply for 30 minutes. Time is
# measured from the first local preparation and never extended on retry.
_RECOVERY = timedelta(minutes=29)


class _Rejected(LinearError):
    """The issuer definitively refused renewal. Require owner reconciliation."""


def _unique(pairs):
    result = dict(pairs)
    _check(len(result) == len(pairs))
    return result


def _check(condition):
    if not condition:
        raise LinearError("Linear app grant failed verification")


def _now():
    return datetime.now(UTC)


def _time(value):
    stamp = datetime.fromisoformat(value)
    _check(stamp.tzinfo is not None)
    return stamp.astimezone(UTC)


def _scopes(values):
    _check(type(values) is list and len(values) == len(_SCOPES) and set(values) == _SCOPES)


def _token(value):
    _check(
        isinstance(value, str)
        and value.isascii()
        and value.isprintable()
        and 0 < len(value) < 8192
        and " " not in value
    )
    return value


def _renew(client_id, refresh_token, client_secret):
    fields = {"grant_type": "refresh_token", "client_id": client_id, "refresh_token": refresh_token}
    if client_secret is not None:
        fields["client_secret"] = client_secret
    data = urlencode(fields).encode("ascii")
    connection = HTTPSConnection("api.linear.app", timeout=20)
    try:
        connection.request(
            "POST",
            "/oauth/token",
            body=data,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
        )
        reply = connection.getresponse()
        if reply.status in (408, 429) or 500 <= reply.status < 600:
            raise OSError("Linear temporarily unavailable")
        if reply.status != 200:
            raise _Rejected("Linear app renewal declined")
        raw = reply.read(65537)
        if not raw or len(raw) > 65536:
            raise OSError("Linear renewal response unavailable")
        try:
            return json.loads(raw, object_pairs_hook=_unique)
        except (UnicodeError, json.JSONDecodeError):
            # A short read may return a truncated success body. Recover the
            # original pending request within the issuer's bounded grace.
            raise OSError("Linear renewal response incomplete") from None
    finally:
        connection.close()


def _owner_file(path, *, secret=False):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        _check(
            info.st_uid == os.getuid()
            and stat.S_ISREG(info.st_mode)
            and stat.S_IMODE(info.st_mode) == 0o600
            and info.st_nlink == 1
            and 0 < info.st_size <= 65536
        )
        data = stream.read(65537)
        _check(len(data) == info.st_size)
        if secret:
            return _token(data.removesuffix(b"\n").decode("ascii"))
        return json.loads(data, object_pairs_hook=_unique)


@contextmanager
def _exclusive(directory):
    fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        info = os.fstat(fd)
        _check(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield fd
    finally:
        os.close(fd)


def _publish(path, directory_fd, fields):
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".writer-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(fields, output, allow_nan=False)
            output.flush()
            os.fsync(output.fileno())
        os.replace(name, path)
        os.fsync(directory_fd)
    finally:
        Path(name).unlink(missing_ok=True)


class AppGrant:
    """One fixed app identity. Serialize renewal across threads and owner checks."""

    def __init__(self, root, descriptor, binding):
        _check(set(descriptor) == _IDENTITY | {"schema", "client_id"})
        _check(descriptor["schema"] in ("uif-linear-pkce-v1", "uif-linear-confidential-pkce-v1"))
        self.confidential = descriptor["schema"] == "uif-linear-confidential-pkce-v1"
        self.client_id = descriptor["client_id"]
        _check(re.fullmatch(r"[A-Za-z0-9_-]{8,160}", self.client_id))
        for name in _IDENTITY:
            value = descriptor[name]
            _check(str(UUID(value)) == value == binding[name])
        _check(binding["creator_ids"] and binding["viewer_id"] not in binding["creator_ids"])
        self.expected = {k: binding[k] for k in (*_IDENTITY, "workspace_key", "team_key")}
        self.path = root / "linear-writer" / "token.json"
        self._lock = Lock()
        self._verified = None
        self._renew_at = None
        self._rejected = None
        self._next_early = None

    def rejected(self, access):
        """Schedule revalidation for the next call, never replay the rejected request."""
        with self._lock:
            if access == self._verified:
                self._rejected = access
                self._renew_at = None

    def _verify_actor(self, access):
        client = LinearClient(access, oauth=True)
        data, _ = client._request(
            """query Writer {
            organization { id urlKey archivedAt }
            viewer { id app active archivedAt organization { id } }
            teams(first: 2) { nodes { id key archivedAt organization { id } }
                              pageInfo { hasNextPage } }
        }""",
            {},
        )
        expected = self.expected
        try:
            _check(data["viewer"]["app"] is True and data["viewer"]["archivedAt"] is None)
            _check(all(expected[k] == v for k, v in client._identity(data).items()))
            client._single_team(data, expected["workspace_id"], expected["team_key"], expected["team_id"])
        except (KeyError, ValueError, TypeError, LinearError):
            raise _Rejected("Linear writer identity did not match") from None

    def _validate(self, state, now):
        _check(
            set(state)
            in (
                _FIELDS,
                _FIELDS | {"verified_for"},
                _FIELDS | {"verified_for", "pending_at"},
                _FIELDS | {"verify_pending"},
            )
        )
        _check("verify_pending" not in state or state["verify_pending"] is True)
        _check("verified_for" not in state or state["verified_for"] == self.expected)
        _check(
            type(state["schema"]) is int
            and state["schema"] == 1
            and state["actor"] == "app"
            and state["client_id"] == self.client_id
            and state["token_type"] == "Bearer"
        )
        redirect = re.fullmatch(
            r"http://(?:localhost|127\.0\.0\.1):([1-9][0-9]{0,4})/oauth/callback", state["redirect_uri"]
        )
        _check(redirect and int(redirect[1]) <= 65535)
        _scopes(state["scope"])
        _token(state["access_token"])
        _token(state["refresh_token"])
        _check(state["access_token"] != state["refresh_token"])
        expiry = _time(state["expires_at"])
        _check(expiry <= now + timedelta(days=1, minutes=1))
        return expiry

    def _rotate(self, state, fd, now):
        # An imported grant without a previous successful owner-bound read
        # cannot be renewed on the strength of a client identifier alone.
        _check(state.get("verified_for") == self.expected)
        secret = _owner_file(self.path.with_name("client-secret"), secret=True) if self.confidential else None
        if "pending_at" in state:
            elapsed = now - _time(state["pending_at"])
            _check(timedelta(0) <= elapsed < _RECOVERY)
        else:
            state["pending_at"] = now.isoformat()
            _publish(self.path, fd, state)
        try:
            reply = _renew(self.client_id, state["refresh_token"], secret)
            _check(isinstance(reply, dict) and "error" not in reply)
            _check(reply["token_type"].casefold() == "bearer")
            scopes = reply["scope"]
            if isinstance(scopes, str):
                scopes = re.split("[ ,]+", scopes)
            _scopes(scopes)
            lifetime = reply["expires_in"]
            if isinstance(lifetime, str) and re.fullmatch("[0-9]{1,5}", lifetime):
                lifetime = int(lifetime)
            _check(type(lifetime) is int and _MARGIN.total_seconds() < lifetime <= 86400)
            # A recovered pair may date to the first submission, not this read.
            expiry = _time(state["pending_at"]) + timedelta(seconds=lifetime)
            replacement = dict(
                state,
                access_token=_token(reply["access_token"]),
                refresh_token=_token(reply["refresh_token"]),
                expires_at=expiry.isoformat(),
            )
            _check(
                replacement["access_token"] != state["access_token"]
                and replacement["refresh_token"] != state["refresh_token"]
            )
        except (LinearError, ValueError, TypeError, KeyError, AttributeError):
            # An explicit denial, scope drift or malformed pair must not induce
            # repeated token submissions. The retained preimage requires review.
            _publish(self.path, fd, dict(state, refused=True))
            raise
        del replacement["pending_at"], replacement["verified_for"]
        replacement["verify_pending"] = True
        # Retain the replacement before any readback. On a failed identity
        # check it remains unusable and the original refresh is not replayed.
        _publish(self.path, fd, replacement)
        self._verified = None
        return replacement

    def _corroborate(self, state, fd):
        access = state["access_token"]
        if self.confidential:
            _owner_file(self.path.with_name("client-secret"), secret=True)
        try:
            self._verify_actor(access)
        except _Rejected:
            _publish(self.path, fd, dict(state, refused=True))
            raise
        except LinearUnauthorized:
            self._rejected = access
            self._renew_at = None
            raise
        if "verified_for" not in state:
            state.pop("verify_pending", None)
            state["verified_for"] = dict(self.expected)
            _publish(self.path, fd, state)
        self._verified = access
        self._rejected = None

    def __call__(self):
        try:
            with self._lock, _exclusive(self.path.parent) as fd:
                now = _now()
                state = _owner_file(self.path)
                expiry = self._validate(state, now)
                early = self._rejected == state["access_token"]
                if "verified_for" not in state:
                    # Neither a new import nor an interrupted replacement has
                    # authority to renew before its own verified identity read.
                    _check(now < expiry and not early)
                    self._corroborate(state, fd)
                elif (
                    "pending_at" not in state
                    and not early
                    and now < expiry
                    and self._verified != state["access_token"]
                ):
                    # Recheck on cold start even within the renewal margin.
                    self._corroborate(state, fd)
                if early and "pending_at" not in state:
                    _check(self._next_early is None or now >= self._next_early)
                if early or "pending_at" in state or expiry <= now + _MARGIN:
                    state = self._rotate(state, fd, now)
                    self._next_early = now + _MARGIN
                    expiry = self._validate(state, _now())
                access = state["access_token"]
                if self._verified != access:
                    _check(_now() < expiry)
                    self._corroborate(state, fd)
                self._renew_at = expiry - _MARGIN
                _check(_now() < expiry)
                return access
        except Exception:  # noqa: BLE001 - Sanitize all unexpected issuer and local errors.
            # Never expose the provider body, OAuth credentials or headers.
            raise LinearError("Linear app authorization unavailable") from None

    def keep_current(self):
        """Use the existing service loop while a monitored invocation is closed."""
        if self._renew_at is None or _now() >= self._renew_at:
            self()
