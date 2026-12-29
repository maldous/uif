"""Local authentication for the optional operations transports."""

import hashlib
import json
import os
import re
import secrets
import sqlite3
import stat
import threading
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

COOKIE = "__Host-uif_operations"
ROLES = ("operator", "admin")
CONFIRMATIONS = frozenset(
    {
        "submit_confirmed_issue",
        "apply_confirmed_configuration",
        "execute_confirmed_repair",
        "confirm_action",
    }
)
ADMIN_OPERATIONS = CONFIRMATIONS | {
    "get_configuration_summary",
    "get_admin_catalog",
    "get_audit_history",
    "pause_delivery",
    "prepare_issue",
    "prepare_configuration_change",
    "prepare_repair",
    "request_reconciliation",
    "drain_delivery",
    "resume_authorized_delivery",
    "restart_uif",
    "shutdown_uif",
}
ASK_EVIDENCE_SCOPES = frozenset(
    {"get_system_status", "list_operations", "get_provider_capacity", "search_logs"}
)
NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")
TOKEN_BYTES = 32
MAX_CREDENTIALS = 256


def permitted(actor: dict, operation: str) -> bool:
    if operation in ADMIN_OPERATIONS and actor["role"] != "admin":
        return False
    if actor["human"] is True:
        return True
    if operation == "get_admin_catalog":
        return False
    if operation in CONFIRMATIONS:
        return False
    scopes = actor["scopes"]
    return operation in scopes and (
        operation != "ask" or ASK_EVIDENCE_SCOPES.issubset(scopes)
    )


def bearer(authorization: str | None) -> str:
    scheme, _, value = (authorization or "").partition(" ")
    return value if scheme.lower() == "bearer" else ""


def _token_digest(token: str) -> bytes | None:
    if not 40 <= len(token) <= 128 or not token.isascii():
        return None
    return hashlib.sha256(token.encode("ascii")).digest()


def _secret_digest(secret: bytes, salt: bytes) -> bytes:
    return hashlib.scrypt(
        secret, salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024**2, dklen=32
    )


def _secret_bytes(secret: str) -> bytes | None:
    try:
        value = secret.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return value if 16 <= len(value) <= 1024 else None


def _private_path(path: Path, kind: int) -> None:
    metadata = path.lstat()
    if (
        stat.S_IFMT(metadata.st_mode) != kind
        or metadata.st_uid != os.geteuid()
        or metadata.st_mode & 0o077
    ):
        raise PermissionError(
            "Operations authentication requires an owner-private path"
        )


@dataclass(frozen=True)
class BrowserSession:
    role: str
    csrf: str
    expires: float
    credential_salt: bytes
    conversation: str = field(default_factory=lambda: secrets.token_hex(24), repr=False)

    @property
    def actor(self) -> dict:
        return {"actor": self.role, "role": self.role, "human": True, "scopes": [], "conversation": self.conversation}

    @property
    def public(self) -> dict:
        return {"actor": self.role, "role": self.role, "csrf": self.csrf}


class Auth:
    """Persist credential digests and retain bounded browser sessions in memory."""

    def __init__(self, directory: Path, *, session_seconds: int = 3600):
        if not 1 <= session_seconds <= 86400:
            raise ValueError("Browser lifetime must be between 1 and 86400 seconds")
        self.session_seconds = session_seconds
        self._lock = threading.RLock()
        self._sessions: dict[bytes, BrowserSession] = {}
        self._directory = Path(directory)
        self._directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._path = self._directory / "credentials.sqlite3"
        _private_path(self._directory, stat.S_IFDIR)
        try:
            descriptor = os.open(
                self._path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600
            )
        except FileExistsError:
            pass
        else:
            os.close(descriptor)
        with self._database() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS role_secrets (
                    role TEXT PRIMARY KEY, salt BLOB NOT NULL, digest BLOB NOT NULL
                );
                CREATE TABLE IF NOT EXISTS machine_tokens (
                    digest BLOB PRIMARY KEY, actor TEXT NOT NULL, role TEXT NOT NULL,
                    scopes TEXT NOT NULL, expires REAL NOT NULL
                );
            """)

    @contextmanager
    def _database(self) -> Iterator[sqlite3.Connection]:
        _private_path(self._directory, stat.S_IFDIR)
        _private_path(self._path, stat.S_IFREG)
        db = sqlite3.connect(self._path, timeout=2)
        try:
            with db:
                yield db
        finally:
            db.close()

    def set_secret(self, role: str, secret: str) -> None:
        value = _secret_bytes(secret)
        if role not in ROLES or value is None:
            raise ValueError(
                "A valid role and secret of 16–1024 UTF-8 bytes are required"
            )
        salt = secrets.token_bytes(16)
        digest = _secret_digest(value, salt)
        with self._lock, self._database() as db:
            db.execute("BEGIN IMMEDIATE")
            for other_salt, other_digest in db.execute(
                "SELECT salt, digest FROM role_secrets WHERE role != ?", (role,)
            ):
                if secrets.compare_digest(
                    _secret_digest(value, other_salt), other_digest
                ):
                    raise ValueError("Roles require different secrets")
            db.execute(
                "INSERT OR REPLACE INTO role_secrets VALUES (?, ?, ?)",
                (role, salt, digest),
            )

    def login(self, secret: str) -> tuple[str, BrowserSession] | None:
        value = _secret_bytes(secret)
        if value is None:
            return None
        with self._database() as db:
            credentials = {
                role: (salt, digest)
                for role, salt, digest in db.execute(
                    "SELECT role, salt, digest FROM role_secrets"
                )
            }
        matched = None
        for role in ROLES:
            salt, expected = credentials.get(role, (bytes(16), bytes(32)))
            if (
                secrets.compare_digest(_secret_digest(value, salt), expected)
                and role in credentials
            ):
                matched = role
        if matched is None:
            return None
        with self._lock, self._database() as db:
            active = db.execute(
                "SELECT salt FROM role_secrets WHERE role = ?", (matched,)
            ).fetchone()
            if active is None or active[0] != credentials[matched][0]:
                return None
            now = time.monotonic()
            self._sessions = {
                digest: session
                for digest, session in self._sessions.items()
                if session.expires > now
            }
            if len(self._sessions) >= MAX_CREDENTIALS:
                return None
            token = secrets.token_urlsafe(TOKEN_BYTES)
            key = _token_digest(token)
            assert key is not None
            session = BrowserSession(
                matched,
                secrets.token_urlsafe(TOKEN_BYTES),
                now + self.session_seconds,
                active[0],
            )
            self._sessions[key] = session
            return token, session

    def browser(self, token: str) -> BrowserSession | None:
        key = _token_digest(token)
        if key is None:
            return None
        with self._lock, self._database() as db:
            session = self._sessions.get(key)
            if session is None:
                return None
            active = db.execute(
                "SELECT salt FROM role_secrets WHERE role = ?", (session.role,)
            ).fetchone()
            if (
                session.expires <= time.monotonic()
                or active is None
                or active[0] != session.credential_salt
            ):
                del self._sessions[key]
                return None
            return session

    def logout(self, token: str) -> None:
        key = _token_digest(token)
        if key is not None:
            with self._lock:
                self._sessions.pop(key, None)

    def issue_token(
        self,
        actor: str,
        scopes: Iterable[str],
        *,
        role: str = "operator",
        ttl_seconds: int = 3600,
    ) -> str:
        scopes = sorted(set(scopes))
        if (
            role not in ROLES
            or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}", actor)
            or not 1 <= ttl_seconds <= 86400 * 30
            or not 1 <= len(scopes) <= 64
            or any(not NAME.fullmatch(scope) for scope in scopes)
            or CONFIRMATIONS.intersection(scopes)
        ):
            raise ValueError("Invalid machine token identity, lifetime, role or scopes")
        if role != "admin" and ADMIN_OPERATIONS.intersection(scopes):
            raise ValueError("Administrative scopes require the admin role")
        token = secrets.token_urlsafe(TOKEN_BYTES)
        now = time.time()
        with self._lock, self._database() as db:
            db.execute("DELETE FROM machine_tokens WHERE expires <= ?", (now,))
            if (
                db.execute("SELECT count(*) FROM machine_tokens").fetchone()[0]
                >= MAX_CREDENTIALS
            ):
                raise ValueError("Machine token capacity reached")
            db.execute(
                "INSERT INTO machine_tokens VALUES (?, ?, ?, ?, ?)",
                (
                    _token_digest(token),
                    f"machine:{actor}",
                    role,
                    json.dumps(scopes),
                    now + ttl_seconds,
                ),
            )
        return token

    def machine(self, token: str) -> dict | None:
        digest = _token_digest(token)
        if digest is None:
            return None
        with self._database() as db:
            row = db.execute(
                "SELECT actor, role, scopes FROM machine_tokens WHERE digest = ? AND expires > ?",
                (digest, time.time()),
            ).fetchone()
        if row is None:
            return None
        actor, role, scopes = row
        return {
            "actor": actor,
            "role": role,
            "human": False,
            "scopes": json.loads(scopes),
        }

    def revoke_token(self, token: str) -> bool:
        digest = _token_digest(token)
        if digest is None:
            return False
        with self._lock, self._database() as db:
            return (
                db.execute(
                    "DELETE FROM machine_tokens WHERE digest = ?", (digest,)
                ).rowcount
                == 1
            )

    def rotate_token(self, token: str) -> str | None:
        digest = _token_digest(token)
        if digest is None:
            return None
        replacement = secrets.token_urlsafe(TOKEN_BYTES)
        with self._lock, self._database() as db:
            changed = db.execute(
                "UPDATE machine_tokens SET digest = ? WHERE digest = ? AND expires > ?",
                (_token_digest(replacement), digest, time.time()),
            ).rowcount
        return replacement if changed == 1 else None
