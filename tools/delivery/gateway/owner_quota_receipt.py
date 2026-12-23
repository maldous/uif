"""Account receipt metadata inside the existing private gateway owner directory.

No credential, provider request content, signer, replay or new authority.
The native generated Caddy call ID and exact request/session/run/issue
metadata identify the failed transport; they do not prove prior effects.
"""
from contextvars import ContextVar
from dataclasses import dataclass, asdict, field
import hashlib
import json
import os
from pathlib import Path
import re
import time

CAP = "subscription_sharing_usage_limit_exceeded"
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")
SESSION = re.compile(r"ses_[A-Za-z0-9]+\Z")
RUN = re.compile(r"run-(?:[0-9a-fA-F]{16}|[0-9]{19,20})\Z")

@dataclass(frozen=True)
class Original:
    call_id: str
    run_id: str
    native_session_id: str
    issue_id: str
    request_sha256: str


def binding(data):
    proxy = data.get("proxy_server_request") or {}
    headers = proxy.get("headers") or {}
    call = data.get("litellm_call_id")
    run = headers.get("x-uif-run-id")
    session = headers.get("x-opencode-session-id")
    if session is None and headers.get("session-id") == headers.get("thread-id"):
        session = headers.get("session-id")
    issue = headers.get("x-uif-issue-id")
    if not (all(type(v) is str for v in (call, run, session, issue))
            and UUID.fullmatch(call) and call == headers.get("x-litellm-call-id")
            and RUN.fullmatch(run) and (SESSION.fullmatch(session) or UUID.fullmatch(session)) and UUID.fullmatch(issue)):
        return None
    return (call, run, session, issue)


def exact_cap(error):
    body = getattr(error, "body", None)
    detail = body.get("error", body) if isinstance(body, dict) else None
    status = getattr(error, "status_code", None)
    return status if (status in (400, 429) and isinstance(detail, dict)
                      and detail.get("code") == CAP) else None


def private_write(root, record):
    root = Path(root)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open(root, flags)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise ValueError("gateway owner directory is not private")
        call = record["call_id"]
        if not UUID.fullmatch(call):
            raise ValueError("not an exact native call id")
        name = "account-quota-" + call + ".json"
        # An immutable owner record: never replace an original or write
        # outside the existing directory. No live provider requests here.
        temporary = "." + name + ".next"
        out = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                      0o600, dir_fd=fd)
        try:
            data = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
            with os.fdopen(out, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.link(temporary, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
        finally:
            os.unlink(temporary, dir_fd=fd)
        os.fsync(fd)
    finally:
        os.close(fd)


@dataclass
class RequestState:
    original: Original | None
    candidates: list = field(default_factory=list)


class OwnerQuotaReceipt:
    def __init__(self, root):
        self.root = Path(root)
        self.state = ContextVar("uif_owner_quota_state", default=None)

    def pre(self, data):
        self.state.set(RequestState(None))
        bound = binding(data)
        if bound is None:
            return
        body = (data.get("proxy_server_request") or {}).get("body")
        if not isinstance(body, dict):
            return
        try:

            # LiteLLM adds UserAPIKeyAuth and other private router objects to
            # metadata before this hook. Hash the canonical actual transport
            # payload only, never owner auth/routing metadata.
            transport = {k:v for k,v in body.items() if k not in {"metadata", "litellm_metadata", "litellm_call_id"}}
            digest = hashlib.sha256(json.dumps(transport, sort_keys=True, separators=(",", ":"),
                                               allow_nan=False).encode()).hexdigest()
        except (TypeError, ValueError):
            return
        self.state.set(RequestState(Original(*bound, digest)))

    def deployment(self, data, error, *, exact_subscription):
        state = self.state.get()
        original = state.original if state is not None else None
        if state is None:
            return
        if original is not None and binding(data) != (original.call_id, original.run_id,
                                                      original.native_session_id, original.issue_id):
            state.candidates.append(None)
            return
        # Different account or unrelated failures on this call leave
        # ambiguous attribution. Native chat-to-responses bridging may notify
        # identical quota more than once for one actual request; identical
        # exact account signals cannot prove or disprove replay. Only the exact known subscription
        # binding and provider code may qualify, never text alone.
        status = exact_cap(error) if exact_subscription else None
        state.candidates.append(status)

    def finish(self, data, error):
        state = self.state.get()
        original = state.original if state is not None else None
        candidates = tuple(state.candidates) if state is not None else ()
        self.state.set(None)
        status = exact_cap(error)
        if status is None or not candidates or any(observed != status for observed in candidates):
            return False
        # Hard-stop is the exact registered account quota result even when
        # receipt custody cannot be qualified. Do not let missing owner
        # metadata or a failed receipt write cause a generic proxy retry.
        if original is None or binding(data) != (original.call_id, original.run_id,
                                                  original.native_session_id, original.issue_id):
            return True
        record = {**asdict(original), "version": 1, "scope": "account",
                  "account": "subscription", "code": CAP, "status": status,
                  "disposition": "unknown", "issued_unix": int(time.time()), "reset_unix": None}
        try:
            private_write(self.root, record)
        except (OSError, ValueError):
            return True  # Hard stop still applies; missing readback cannot qualify scope.
        return True


@dataclass(frozen=True)
class RejectedAccount:
    original: Original
    account: str
    deployment: str
    expires: float


class RetryAccountDiversity:
    """Prefer another eligible account on an existing exact client retry only.

    No request is generated, and no account-wide state survives the bounded
    in-process correlation. Require Caddy's final HTTP429 access receipt,
    not a callback or a model's assertion of pre-output status.
    """
    def __init__(self, root):
        self.log = Path(root) / "requests.jsonl"
        self.pending = {}
        self.candidates = ContextVar("uif_diversity_candidates", default=None)

    @staticmethod
    def key(original):
        return (original.run_id, original.native_session_id, original.issue_id, original.request_sha256)

    @staticmethod
    def vendor_429(error):
        from litellm import RateLimitError
        from litellm.litellm_core_utils.exception_mapping_utils import provider_origin_status
        return (isinstance(error, RateLimitError) and error.status_code == 429
                and error.category == "vendor_rate_limit" and provider_origin_status(error) == 429
                and getattr(getattr(error, "response", None), "status_code", None) == 429)

    def pre(self):
        self.candidates.set([])

    def deployment(self, original, data, error, account, deployment):
        rows = self.candidates.get()
        if rows is None:
            return
        exact = original is not None and binding(data) == (original.call_id, original.run_id,
                                                           original.native_session_id, original.issue_id)
        rows.append((account, deployment) if exact and account and deployment
                    and self.vendor_429(error) else None)

    def finish(self, original, data, error):
        rows = self.candidates.get() or []
        self.candidates.set(None)
        if (original is None or not self.vendor_429(error) or not rows or rows[0] is None
                or any(row != rows[0] for row in rows)
                or binding(data) != (original.call_id, original.run_id, original.native_session_id, original.issue_id)):
            return
        now = time.monotonic()
        self.pending = {k: r for k, r in self.pending.items() if r.expires > now}
        key = self.key(original)
        if len(self.pending) >= 4096 and key not in self.pending:
            return
        self.pending[key] = RejectedAccount(original, *rows[0], now + 120)

    def rejected_account(self, original):
        if original is None:
            return None
        prior = self.pending.get(self.key(original))
        if prior is None or prior.expires <= time.monotonic() or prior.original.call_id == original.call_id:
            return None
        try:
            fd = os.open(self.log, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
            try:
                st = os.fstat(fd)
                import stat
                if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o077:
                    return None
                start = max(0, st.st_size - 256 * 1024)
                os.lseek(fd, start, os.SEEK_SET)
                raw = os.read(fd, 256 * 1024)
            finally:
                os.close(fd)
        except OSError:
            return None
        for line in reversed(raw.splitlines()):
            try:
                row = json.loads(line)
            except (ValueError, TypeError):
                continue
            old = prior.original
            if not isinstance(row, dict) or row.get("request_id") != old.call_id:
                continue
            if (row.get("call") == old.call_id and row.get("run") == old.run_id
                    and row.get("session") == old.native_session_id and row.get("issue_id") == old.issue_id
                    and row.get("deployment") == prior.deployment and row.get("status") == 429):
                # Consume a single existing retry. A later verified failure can
                # independently establish the next request-local preference.
                self.pending.pop(self.key(original), None)
                return prior.account
            return None
        return None
