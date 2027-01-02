"""Durable incident projection over allowlisted Operations observations."""

import json
from hashlib import sha256

from .ops_health import OVERDUE_RETRY, OWNER_SIGNALS

SCHEMA = """
create table if not exists incident_cursor(
    project text primary key, after_seq integer not null, armed_at text not null
);
create table if not exists incident(
    id text primary key, project text not null, component text not null,
    category text not null, operation text, issue text, first_seen text not null,
    last_seen text not null, release text, evidence_seq integer,
    stage text not null, outcome text not null, observations integer not null,
    state text not null, severity text not null, recovered_at text
);
create index if not exists incident_order on incident(project,last_seen desc,id);
create index if not exists incident_recovery on incident(project,operation,component,category,state);
"""

_TERMINAL = {"done", "canceled", "excluded"}
_UNCERTAIN = {
    "Uncertain",
    "InferenceUncertain",
    "InferenceAccountingPending",
    "LinearUncertain",
    "PublicationUncertain",
    "stopped_reconcile_original",
}
_OUTCOMES = {
    "CapacityError": "provider_capacity",
    "LinearRateLimited": "linear_rate_limit",
    "PermissionError": "access_failure",
    "ReviewExhausted": "review_exhausted",
    "PublicationBlocked": "publication_blocked",
    "PublicationUnavailable": "publication_unavailable",
}
_HEALTH = {
    "Intake": "intake_freshness",
    "Storage": "disk_pressure",
    **{
        label: f"{kind}_health"
        for kind, label in OWNER_SIGNALS.items()
        if kind != "maintenance"
    },
}


def _identity(project, component, category, operation):
    key = json.dumps([project, component, category, operation], separators=(",", ":"))
    return sha256(key.encode()).hexdigest()[:20]


def arm(conn, project, latest, now):
    # Historic event backfills and imported journals are evidence, not live alerts.
    conn.execute(
        "insert into incident_cursor values(?,?,?) on conflict do nothing",
        (project, latest, now),
    )


def _record(conn, project, component, category, event, *, immediate, issue=None):
    operation = event["operation"]
    identity = _identity(project, component, category, operation)
    state = "open" if immediate else "watching"
    severity = (
        "high" if category in {"uncertain_effect", "disk_pressure"} else "warning"
    )
    conn.execute(
        """insert into incident values(?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,null)
        on conflict(id) do update set
          issue=coalesce(excluded.issue,incident.issue),
          last_seen=excluded.last_seen, release=coalesce(excluded.release,incident.release),
          evidence_seq=excluded.evidence_seq, stage=excluded.stage, outcome=excluded.outcome,
          observations=incident.observations+1,
          state=case when excluded.state='open' or incident.state in ('watching','open')
                     then 'open' else 'watching' end,
          recovered_at=null
        where excluded.last_seen > incident.last_seen
          and (incident.recovered_at is null or excluded.last_seen > incident.recovered_at)""",
        (
            identity,
            project,
            component,
            category,
            operation,
            issue,
            event["at"],
            event["at"],
            event["release"],
            event["seq"],
            event["stage"],
            event["outcome"],
            state,
            severity,
        ),
    )


def _recover(conn, at, project, *, operation=None, component=None, category=None):
    # A newer positive observation ends this symptom's episode, without asserting
    # root cause, verified recovery at the destination, or external issue closure.
    conn.execute(
        """update incident set state='signal_cleared',recovered_at=?
        where project=? and operation is ? and last_seen<? and state in ('open','watching')
          and (? is null or component=?) and (? is null or category=?)
          and category!='uncertain_effect'""",
        (at, project, operation, at, component, component, category, category),
    )


def observe_events(conn, project, columns, latest, *, limit=500):
    cursor = conn.execute(
        "select after_seq,armed_at from incident_cursor where project=?", (project,)
    ).fetchone()
    if cursor is None:
        return
    after, armed_at = cursor
    if after == latest:
        return
    events = conn.execute(
        f"select {columns} from event where seq>? and at>=? "
        "and not exists(select 1 from imported where fingerprint=event.fingerprint) "
        "order by seq limit ?",
        (after, armed_at, limit),
    ).fetchall()
    for event in events:
        operation, stage, outcome = event["operation"], event["stage"], event["outcome"]
        if stage == "poll" and not operation:
            if outcome == "success":
                _recover(conn, event["at"], project, component="coordinator")
            elif event["level"] == "error":
                _record(
                    conn,
                    project,
                    "coordinator",
                    _OUTCOMES.get(outcome, "poll_failures"),
                    event,
                    immediate=False,
                )
        elif operation:
            if stage in _TERMINAL and outcome in {"confirmed", "success"}:
                _recover(conn, event["at"], project, operation=operation)
            elif outcome in _UNCERTAIN:
                _record(
                    conn, project, "delivery", "uncertain_effect", event, immediate=True
                )
            elif event["level"] == "error" and outcome not in {"Hold", "DuplicateOutcome"}:
                _record(
                    conn,
                    project,
                    "delivery",
                    _OUTCOMES.get(outcome, "delivery_failures"),
                    event,
                    immediate=False,
                )
    conn.execute(
        "update incident_cursor set after_seq=? where project=?",
        (events[-1]["seq"] if len(events) == limit else latest, project),
    )


def observe_health(conn, project, report, normalize):
    sampled = normalize(report["observed_at"])
    for row in report["items"][:128]:
        component = row["component"]
        category = _HEALTH.get(component)
        if component == "Delivery" and row["reason"] == OVERDUE_RETRY:
            category = "overdue_retry"
        observed = normalize(row["observed_at"])
        if not category or not observed:
            continue
        if row["state"] == "current":
            _recover(conn, observed, project, component=component, category=category)
        elif row["state"] == "attention":
            # Staleness first becomes observable after the last successful scan.
            # The stale scan's timestamp alone would prevent recurrence detection.
            at = sampled if component == "Intake" else observed
            if at is None:
                continue
            _record(
                conn,
                project,
                "delivery" if category == "overdue_retry" else component,
                category,
                {
                    "at": at,
                    "operation": row["operation"],
                    "release": row["release"],
                    "seq": None,
                    "stage": "health",
                    "outcome": row["reason"],
                },
                immediate=True,
                issue=row["issue"],
            )


def summary(conn, project):
    cursor = conn.execute(
        "select after_seq,armed_at from incident_cursor where project=?", (project,)
    ).fetchone()
    items = conn.execute(
        "select * from incident where project=? and state='open' order by last_seen desc,id limit 51",
        (project,),
    ).fetchall()
    return {
        "state": "initialized" if cursor else "unobserved",
        "after": cursor["after_seq"] if cursor else None,
        "armed_at": cursor["armed_at"] if cursor else None,
        "items": [dict(row) for row in items[:50]],
        "truncated": len(items) > 50,
    }


def investigate(conn, project, identity):
    incident = conn.execute(
        "select * from incident where project=? and id=? and state!='watching'",
        (project, identity),
    ).fetchone()
    if not incident:
        return None
    return {
        "incident": dict(incident),
        "scope": {"environment": "coordinator_runtime", "impact": "unknown"},
        "investigation": {
            "root_cause": "undetermined",
            "destination_recovery": "unverified",
        },
        "corrective_action": {
            "state": "requires_commissioned_owner",
            "effect": "unattempted",
        },
    }


def _accounting_receipt(read, incident):
    """Require an unbroken original request chain in one read-only snapshot."""
    import re

    from .engine import _INFERENCE_IDENTITY, _INFERENCE_OUTCOMES, require
    from .ops_history import _time

    operation = incident["operation"]
    rows = read(
        """select 0,id,body from operations where state='done'
           and json_extract(body,'$.op')=?
           union all select seq,at,data from events where op=? order by 1 limit 10002""",
        (operation, operation),
    )
    require(1 < len(rows) <= 10001)
    zero, issue, body = rows[0]
    op = json.loads(body)
    require(
        zero == 0
        and op["stage"] == "done"
        and op["id"] == issue
        and op["op"] == operation
        and op["origin_project"] == incident["project"]
        and incident["issue"] in (None, issue)
        and "inference_pending" not in op
    )
    seen = set()
    markers = []
    pending = uncertain = cleared = None
    for seq, stamp, raw in rows[1:]:
        event = json.loads(raw)
        outcome = event["outcome"]
        require(seq > 0 and outcome != "unexpected_billing")
        if outcome not in _UNCERTAIN and outcome not in _INFERENCE_OUTCOMES:
            require("request_id" not in event)
            continue
        at = _time(stamp)
        require(
            at
            and stamp == event["at"]
            and event["operation"] == operation
            and event["issue"] == issue
            and event["generation"] == op["owner"]
            and type(event["attempt"]) is int
            and event["attempt"] > 0
        )
        if outcome in _UNCERTAIN:
            # Other effect families share this incident key. Never clear those.
            require(
                outcome in {"InferenceUncertain", "InferenceAccountingPending"}
                and uncertain
                and event["attempt"] == uncertain["attempt"]
                and at > _time(uncertain["at"])
                and event.get("request_id", uncertain["request_id"])
                == uncertain["request_id"]
            )
            markers.append((seq, at, event["stage"], outcome))
            continue
        identity = tuple(event[k] for k in _INFERENCE_IDENTITY)
        request = event["request_id"]
        require(
            all(
                isinstance(event[k], str) and event[k]
                for k in _INFERENCE_IDENTITY
                if k != "attempt"
            )
        )
        if outcome == "inference_intent":
            require(pending is None and request not in seen)
            seen.add(request)
            pending = identity
            continue
        require(pending == identity)
        if outcome == "inference_uncertain":
            require(uncertain is None and cleared is None)
            uncertain = event
            continue
        if uncertain:
            require(
                markers
                and type(event["cost"]) is int
                and event["cost"] == 0
                and at > markers[-1][1]
            )
            if outcome == "inference_denied":
                require(
                    event["action"] == "provider_refusal_verified"
                    and type(event["http_status"]) is int
                    and 400 <= event["http_status"] < 600
                    and re.fullmatch("[a-f0-9]{64}", event["receipt_sha256"])
                )
            else:
                require(
                    outcome == "usage_verified"
                    and re.fullmatch("[a-f0-9]{64}", event["receipt"])
                    and event["receipt"] == uncertain["lookup_digest"]
                    and re.fullmatch("[a-f0-9]{64}", event["generation_digest"])
                    and event["generation_digest"] == uncertain["generation_digest"]
                    and op["receipt_claims"][event["generation_digest"]]
                    == [request, event["receipt"]]
                )
            cleared = at
            uncertain = None
        pending = None
    require(
        pending is None
        and cleared
        and len(markers) == incident["observations"]
        and markers[0][1] == incident["first_seen"]
        and markers[-1]
        == (
            incident["evidence_seq"],
            incident["last_seen"],
            incident["stage"],
            incident["outcome"],
        )
    )
    return cleared


def present(read, incident):
    """Overlay verified resolution only. Never rewrite incident or journal history."""
    if (
        incident["state"] == "open"
        and incident["category"] == "uncertain_effect"
        and incident["outcome"] == "InferenceAccountingPending"
    ):
        try:
            return {
                **incident,
                "state": "signal_cleared",
                "recovered_at": _accounting_receipt(read, incident),
            }
        except (
            RuntimeError,
            ValueError,
            LookupError,
            TypeError,
            OverflowError,
            OSError,
        ):
            pass
    return incident
