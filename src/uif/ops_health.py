"""Read-only doctor for operator, CLI and remote observation. No scheduling or effects."""

from datetime import datetime, UTC
from hashlib import sha256
import json


OVERDUE_RETRY = "Deferred operation retry is over two minutes late"
OWNER_SIGNALS = {
    "access": "Credential scope",
    "provider": "Inference capacity",
    "maintenance": "Maintenance",
    "foo": "Foo host",
    "systemd": "User systemd",
    "itervox": "Itervox",
    "github": "GitHub",
    "linear": "Linear",
    "sentry": "Sentry",
    "deployment": "Deployment",
}


def report(status, history, operations, *, signals=(), now=None):
    now = now or datetime.now(UTC)
    findings = []
    release = status["release"]

    def record(component, state, reason, reference, *, at=None, op=None, reading=None):
        operation = op.get("operation") if op else None
        issue = op.get("issue") if op else None
        # Stable across refreshes and surfaces. Excludes the viewer and request time.
        identity = json.dumps(
            [release, component, state, reason, operation, issue, reference],
            separators=(",", ":"),
        )
        finding = sha256(identity.encode()).hexdigest()[:20]
        findings.append(
            dict(
                id=finding,
                component=component,
                state=state,
                reason=reason,
                reference=reference,
                operation=operation,
                issue=issue,
                observed_at=at,
                reading=reading,
                release=release,
                link="#health/" + finding,
            )
        )

    def age_seconds(source):
        try:
            return (now - datetime.fromisoformat(source["last_sync"])).total_seconds()
        except (KeyError, TypeError, ValueError, OverflowError):
            return None

    age = age_seconds(status)
    if status.get("state") == "standby":
        state, reason = "unknown", "Intake intentionally disabled in standby"
    elif age is None or age < 0:
        state, reason = "unknown", "No valid scan time"
    elif age > 60:
        state, reason = "attention", "Last authenticated scan is over one minute old"
    else:
        state, reason = "current", "Recent authenticated scan"
    record(
        "Intake",
        state,
        reason,
        "get_system_status",
        at=status.get("last_sync"),
        reading=age,
    )
    free = status["disk_free"]
    low = free < 1024**3
    record(
        "Storage",
        "attention" if low else "current",
        "Less than one GiB available" if low else "Disk reserve available",
        "get_system_status",
        at=status["observed_at"],
        reading=free,
    )
    gaps = len(history.get("gaps", []))
    lag = age_seconds(history)
    impaired = (
        status.get("history") != "observing"
        or lag is None
        or not 0 <= lag <= 10
        or history.get("state") != "observed"
        or history.get("archive_state") in {"integrity_error", "unavailable"}
    )
    record(
        "History",
        "attention" if impaired or gaps else "current",
        "Observation or archive unavailable"
        if impaired
        else "Gaps in retained evidence"
        if gaps
        else "Index observing",
        "get_history",
        at=history.get("last_sync"),
        reading=gaps,
    )
    for op in operations["items"]:
        if op.get("stage") in {"done", "excluded", "canceled"}:
            continue
        if op.get("error"):
            retry_at = op.get("retry_at")
            overdue = (
                status.get("state") == "current"
                and op["error"] not in {"Hold", "DuplicateOutcome"}
                and type(retry_at) in (int, float)
                and 0 < retry_at < now.timestamp() - 120
            )
            record(
                "Delivery",
                "attention",
                OVERDUE_RETRY if overdue else "Original operation requires readback",
                "get_operation_timeline",
                at=status["observed_at"],
                op=op,
            )
    if operations.get("truncated"):
        record(
            "Delivery",
            "unknown",
            "Operation window incomplete",
            "list_operations",
            at=status["observed_at"],
        )
    # Only allowlisted metadata from an independent owner-supplied observation.
    for kind, label in OWNER_SIGNALS.items():
        entries = [s for s in signals if isinstance(s, dict) and s.get("kind") == kind]
        stamp = None
        state, reason = "unknown", "No fresh observation"
        if len(entries) == 1:
            row = entries[0]
            try:
                observed = datetime.fromisoformat(row["observed_at"])
                expiry = datetime.fromisoformat(row["valid_until"])
                if observed <= now < expiry and (now - observed).total_seconds() <= 300:
                    stamp = observed.astimezone(UTC).isoformat()
                    if row["state"] in {"available", "clear", "healthy", "current"}:
                        state, reason = "current", "Verified by source"
                    elif row["state"] in {
                        "expiring",
                        "expired",
                        "throttled",
                        "exhausted",
                        "unavailable",
                        "scheduled",
                        "degraded",
                        "drift",
                        "regression",
                        "stalled",
                    }:
                        state, reason = "attention", row["state"].capitalize()
            except (TypeError, ValueError, KeyError):
                pass
        record(label, state, reason, "get_health_report", at=stamp)
    return dict(
        state=next(
            s
            for s in ("attention", "unknown", "current")
            if any(r["state"] == s for r in findings)
        ),
        observed_at=now.isoformat(),
        items=findings,
    )
