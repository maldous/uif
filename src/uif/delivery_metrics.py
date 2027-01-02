"""Bounded local delivery evidence. Absent attribution stays unknown."""

from datetime import datetime


def summary(db):
    counts = db.execute("""
        select count(*), coalesce(sum(state='done'),0),
               coalesce(sum(state='done' and json_extract(body,'$.attempt')=1),0),
               coalesce(sum(max(json_extract(body,'$.attempt')-1,0)),0),
               coalesce(sum(coalesce(json_extract(body,'$.attempt')>1,0)),0),
               count(json_extract(body,'$.inference_pending'))
        from operations where state!='excluded'
    """).fetchone()
    rows = db.execute("""
        select at, op, json_extract(data,'$.outcome'), json_extract(data,'$.stage'),
               json_extract(data,'$.action'), json_extract(data,'$.request_id')
        from events where op is not null order by seq desc limit 10000
    """).fetchall()
    delays, deferred = [], {}
    uncertain, reconciled = set(), set()
    corrections = interventions = 0
    for at, op, outcome, stage, action, request in reversed(rows):
        if action == "recheck_original":
            deferred.setdefault(op, at)
        if outcome == "confirmed" and op in deferred:
            elapsed = (datetime.fromisoformat(at) - datetime.fromisoformat(deferred.pop(op))).total_seconds()
            if elapsed >= 0:
                delays.append(round(elapsed))
        if stage == "review" and outcome == "findings":
            corrections += 1
        if outcome == "inference_uncertain":
            uncertain.add((op, request))
            reconciled.discard((op, request))
        if outcome in ("usage_verified", "inference_denied", "tool_response"):
            if (op, request) in uncertain:
                reconciled.add((op, request))
        if action == "provider_refusal_verified":
            interventions += 1
    return dict(operations=counts[0], delivered=counts[1], single_build_deliveries=counts[2],
                additional_builds=counts[3], retried_operations=counts[4], pending_accounting=counts[5],
                retained_events=dict(rows=len(rows), review_corrections=corrections,
                                     uncertain_requests=len(uncertain), reconciled_requests=len(reconciled),
                                     recorded_owner_refusals=interventions,
                                     recovered_stages=len(delays), longest_recovery_seconds=max(delays, default=None)))
