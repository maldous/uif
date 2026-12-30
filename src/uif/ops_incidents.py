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
