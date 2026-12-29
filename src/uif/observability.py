"""Optional, bounded Sentry envelope delivery for the isolated Python zipapp."""

from datetime import UTC, datetime
from hashlib import sha256
import http.client
import json
import math
import re
from threading import Lock, Thread
import time
from uuid import UUID, uuid4


# Never pass arbitrary fields, exception text, or local variables to the transport.
_STAGES = {
    "poll",
    "new",
    "associate",
    "started",
    "build",
    "review",
    "push",
    "pr",
    "merge",
    "destination",
    "evidence",
    "done_write",
}
_ERRORS = {
    "LinearError": "tracker",
    "LinearRateLimited": "tracker_throttled",
    "LinearUncertain": "tracker_uncertain",
    "WorkerError": "worker",
    "CapacityError": "capacity",
    "InferenceUncertain": "inference_uncertain",
    "PublicationError": "publication",
    "PublicationUnavailable": "publication_unavailable",
    "PublicationUncertain": "publication_uncertain",
    "Uncertain": "uncertain",
    "TimeoutError": "timeout",
    "OperationalError": "storage",
    "OSError": "system",
    "RuntimeError": "runtime",
}
_DSN = re.compile(
    r"https://([0-9a-f]{32})@(o[1-9][0-9]{0,19}\.ingest(?:\.us)?\.sentry\.io)/([1-9][0-9]{0,19})"
)


def envelope(revision, stage, reason, operation, environment):
    """Build a single error event from closed vocabularies and a release SHA."""
    tags = {"component": "coordinator", "stage": stage, "reason": reason}
    if operation:
        tags["correlation"] = sha256(UUID(operation).bytes).hexdigest()[:16]
    event = {
        "event_id": uuid4().hex,
        "timestamp": datetime.now(UTC).isoformat(),
        "level": "error",
        "platform": "python",
        "environment": environment,
        "release": revision,
        "message": f"UIF {stage} {reason}",
        "fingerprint": ["uif", stage, reason],
        "tags": tags,
    }
    parts = ({"event_id": event["event_id"]}, {"type": "event"}, event)
    return b"".join(
        json.dumps(part, separators=(",", ":")).encode() + b"\n" for part in parts
    )


def submit(endpoint, body):
    """One TLS request. Do not follow redirects, read response bodies or retry."""
    key, host, project = endpoint
    connection = http.client.HTTPSConnection(host, timeout=3)
    try:
        connection.request(
            "POST",
            f"/api/{project}/envelope/",
            body,
            {
                "Content-Type": "application/x-sentry-envelope",
                "X-Sentry-Auth": f"Sentry sentry_version=7, sentry_key={key}",
            },
        )
        with connection.getresponse() as response:
            limited = response.getheader("X-Sentry-Rate-Limits")
            return response.status, limited, response.getheader("Retry-After")
    finally:
        connection.close()


def cooldown(status, limits, retry):
    # Respect the longest advertised pause, even for a different category.
    if status == 429 or limits or retry:
        try:
            values = [math.ceil(float(retry or 0))]
            if limits:
                values.extend(
                    math.ceil(float(v.split(":", 1)[0])) for v in limits.split(",")
                )
            return max(3600, *values)
        except (ValueError, OverflowError):
            return 86400
    return 0 if 200 <= status < 300 else 3600


class Reporter:
    """At most one delivery in flight, no queue, no retry or shutdown wait."""

    def __init__(self, dsn, revision, *, transport=submit, clock=time.monotonic):
        match = _DSN.fullmatch(dsn)
        if not match or not re.fullmatch(r"[0-9a-f]{40}", revision):
            raise ValueError("Invalid reporting configuration")
        self.endpoint = match.groups()
        self.revision = revision
        self.transport = transport
        self.clock = clock
        self.lock = Lock()
        self.last = {}
        self.next_send = 0
        self.busy = False

    def __call__(self, event):
        try:
            if event.get("action") not in ("recheck_original", "bounded_backoff"):
                return
            stage = event["stage"]
            reason = _ERRORS.get(event["outcome"])
            if stage not in _STAGES or not reason:
                return
            with self.lock:
                now = self.clock()
                if (
                    self.busy
                    or now < self.next_send
                    or now < self.last.get((stage, reason), 0)
                ):
                    return
                body = envelope(
                    self.revision, stage, reason, event.get("operation"), "production"
                )
                self.last[stage, reason] = now + 86400
                self.next_send = now + 3600
                self.busy = True
                try:
                    Thread(target=self._deliver, args=(body,), daemon=True).start()
                except Exception:
                    self.busy = False
        except Exception:
            # Telemetry never changes the original operation or its retry policy.
            return

    def _deliver(self, body):
        delay = 3600
        try:
            delay = cooldown(*self.transport(self.endpoint, body))
        except Exception:
            pass
        finally:
            with self.lock:
                self.next_send = max(self.next_send, self.clock() + delay)
                self.busy = False


def configured(read, directory, revision):
    try:
        return Reporter(read(directory / "sentry.dsn"), revision)
    except Exception:
        return None
