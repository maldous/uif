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
