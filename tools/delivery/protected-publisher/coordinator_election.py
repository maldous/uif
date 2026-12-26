"""Lease participation inside the existing deterministic Foo publisher.

Neither command-line identity nor provider availability authorizes a publisher.
The enrolled finish-document entrypoint constructs the contender *after* its
ordinary exact original-run and destination checks. No listener, credentials,
model requests, scheduler or side-effect API is added here.
"""
from dataclasses import dataclass
import re
from uuid import uuid4


@dataclass(frozen=True)
class DeliveryScope:
    issue: str
    run: str
    original_digest: str

    def __post_init__(self):
        if (not re.fullmatch(r"[A-Z][A-Z0-9]*-[1-9][0-9]*", self.issue)
                or not re.fullmatch(r"run-[0-9a-f]{16}", self.run)
                or not re.fullmatch(r"[0-9a-f]{64}", self.original_digest)):
            raise ValueError("exact issue, original run and binding digest required")


class Participant:
    """In-process contender using the one stable receiver credential boundary.

    Only trusted publisher code can supply the pinned scope reader. It must
    independently re-read the existing allowed run, original and destination
    before returning the account-neutral DeliveryScope. Failure is not eligible.
    A token this class returns is never exported or passed to a model worker.
    """
    _ENTRYPOINT = ("--issue",)

    def __init__(self, authority, argv_kind: tuple[str, ...], scope: DeliveryScope,
                 read_scope, *, ttl_seconds: int):
        if argv_kind != self._ENTRYPOINT or not isinstance(scope, DeliveryScope):
            raise ValueError("existing publisher entrypoint and custody scope required")
        if type(ttl_seconds) is not int or ttl_seconds <= 0:
            raise ValueError("positive lease duration required")
        # --auto is an existing wake/dispatcher, not a credential writer.
        self.actor = f"finish-document:issue:{uuid4().hex}"
        self.authority, self.scope, self.read_scope = authority, scope, read_scope
        self.ttl_seconds = ttl_seconds
        self._token = None

    def _eligible(self) -> bool:
        return self.read_scope() == self.scope

    def authorize(self):
        """Callback for Receiver egress, in addition to its current-epoch check."""
        if not self._eligible():
            raise RuntimeError("original publisher scope changed")

    def tick(self):
        eligible = self._eligible()
        if self._token is not None:
            if self.authority.renew(self._token, eligible=eligible, ttl_seconds=self.ttl_seconds):
                return self._token
            self._token = None
        if eligible:
            self._token = self.authority.acquire(
                self.actor, eligible=True, ttl_seconds=self.ttl_seconds)
        return self._token

    def close(self):
        """Called after effect/readback exits; stale owners cannot release successors."""
        if self._token is not None:
            self.authority.release(self._token)
            self._token = None
