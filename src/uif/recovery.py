"""Ordered ordinary routes and separately enrolled recovery routes. No discovery or credentials."""

from datetime import UTC, datetime
import json
import re

from .engine import _INFERENCE_IDENTITY, require, moment
from .worker import _unique, _approved_routes, _CONTRACT_CHECKS


def plan(read_current, identity, adapter, eligible):
    """An absent policy retains ordinary delivery. A present policy is restrictive."""
    try:
        original = read_current()
    except FileNotFoundError:
        return None
    policy = json.loads(original, object_pairs_hook=_unique)
    require(isinstance(policy, dict))
    recovery = policy.pop("recovery_only", {})
    require(
        set(policy)
        == {
            "identity",
            "account",
            "routes",
            "public_only",
            "defaults_verified",
            "owner_receipt",
            "review_receipt",
            "account_receipt",
            "valid_from",
            "expires",
        }
    )
    require(policy["identity"] == identity and policy["account"] == adapter.account)
    require(policy["public_only"] is True and policy["defaults_verified"] is True)
    for name in ("owner_receipt", "review_receipt", "account_receipt"):
        require(
            isinstance(policy[name], str) and re.fullmatch("[0-9a-f]{64}", policy[name])
        )
    start, end = moment(policy["valid_from"]), moment(policy["expires"])
    rows = policy["routes"]
    require(isinstance(rows, list) and 0 < len(rows) <= len(eligible))
    if recovery != {}:
        require(
            isinstance(recovery, dict)
            and set(recovery)
            == {
                "pairs",
                "enrollment_receipt",
                "disclosure_receipt",
                "zero_cost_receipt",
            }
        )
        for name in ("enrollment_receipt", "disclosure_receipt", "zero_cost_receipt"):
            require(
                isinstance(recovery[name], str)
                and re.fullmatch("[0-9a-f]{64}", recovery[name])
            )
        require(isinstance(recovery["pairs"], list) and recovery["pairs"])
    extra = recovery.get("pairs", [])
    ordered = []
    for index, row in enumerate(rows + extra):
        require(
            isinstance(row, list)
            and len(row) == 3
            and all(
                isinstance(item, str)
                and item.strip() == item
                and 0 < len(item) <= 100
                and item.isprintable()
                for item in row
            )
        )
        route = tuple(row[:2])
        require((route in eligible) == (index < len(rows)))
        require(route not in [pair for pair, _ in ordered])
        ordered.append((route, row[2]))

    def validate():
        require(start <= datetime.now(UTC) < end and read_current() == original)

    validate()
    if extra:
        _approved_routes([pair for pair, _ in ordered[len(rows) :]])
    return tuple(ordered[: len(rows)]), validate, tuple(ordered[len(rows) :])


def resume(journal, op, grant, fingerprint, ordinary, recovery, *, evidence=None):
    """Order a fresh attempt only from locally paired receipts under this grant."""
    attempt = op.get("attempt", 1)
    require(type(attempt) is int and attempt >= 1)
    if attempt == 1:
        return ordinary, recovery, False
    policy = json.loads(grant, object_pairs_hook=_unique)
    start, end = moment(policy["valid_from"]), moment(policy["expires"])
    now = datetime.now(UTC)
    require(start <= now < end)
    with journal.connection() as db:
        row = db.execute("select state,body from operations where id=?", (op["id"],)).fetchone()
        require(row is not None and row[0] == "build")
        active = json.loads(row[1], object_pairs_hook=_unique)
        require(all(active[k] == op[k] for k in (
            "op", "id", "owner", "scope", "request_key", "attempt", "origin_project", "repository_id"
        )))
        require("inference_pending" not in active and active.get("provider_not_before", 0) <= now.timestamp())
        rows = db.execute("select at,data from events where op=? order by seq", (op["op"],)).fetchall()

    # Journal pruning can remove an intent. Never infer that it was submitted,
    # or credit an old or differently authorized throttle to this attempt.
    seen = set()
    pending = None
    throttled = set()
    failed = {}
    quality = {}
    allowed = dict(ordinary + recovery)
    common = {*_INFERENCE_IDENTITY, "at", "outcome", "grant_sha256", "request_id_source",
              "free_remaining_before"}
    for seq, (at, raw) in enumerate(rows):
        event = json.loads(raw, object_pairs_hook=_unique)
        if event.get("grant_sha256") != fingerprint:
            if "request_id" in event or "grant_sha256" in event:
                # A newer grant or ordinary request ends this authorization epoch.
                # Restoring the old file must not revive superseded decisions.
                seen.clear()
                pending = None
                throttled.clear()
                failed.clear()
                quality.clear()
            continue
        route = event["model"], event["endpoint"]
        key = event["request_id"]
        if not (
            event["operation"] == op["op"] and event["issue"] == op["id"]
            and event["generation"] == op["owner"] and event["at"] == at
            and start <= moment(at) <= now and type(event["attempt"]) is int
            and 0 < event["attempt"] < attempt and event["request_id_source"] == "local"
            and route in allowed and re.fullmatch("[0-9a-f]{32}", key)
            and type(event.get("free_remaining_before")) is int and event["free_remaining_before"] > 0
        ):
            return ordinary, recovery, False
        outcome = event["outcome"]
        if outcome == "inference_intent":
            if pending is not None or key in seen or event.keys() != common:
                return ordinary, recovery, False
            seen.add(key)
            pending = event
            continue
        if pending is None or not all(event[k] == pending[k] for k in _INFERENCE_IDENTITY):
            return ordinary, recovery, False
        require(moment(pending["at"]) <= moment(at))
        require(pending["free_remaining_before"] == event["free_remaining_before"])
        pending = None
        details = event.keys() - common
        zero = type(event.get("cost")) is int and event["cost"] == 0
        # A successful probe alone does not clear an earlier task failure.
        if (outcome == "throttled" and event.get("throttle_signal") == "plain_429"
                and details == {"throttle_signal"}):
            throttled.add(route)
            failed[route] = seq
        elif (outcome == "throttled" and event.get("throttle_signal") == "retry_after"
              and details == {"throttle_signal", "retry_not_before"}
              and type(event["retry_not_before"]) in (int, float)
              and 0 <= event["retry_not_before"] <= now.timestamp()):
            # The previous deadline has elapsed. Retain quality and order
            # failures within each group, but require fresh ordinary throttles
            # before any recovery-only disclosure.
            throttled.clear()
            failed[route] = seq
        elif (outcome in ("tool mismatch", "malformed tool response")
              and zero and (details == {"cost"} or (
                  details == {"cost", "contract_check"}
                  and isinstance(event["contract_check"], str)
                  and event["contract_check"] in _CONTRACT_CHECKS[outcome]
              ))):
            throttled.discard(route)
            failed[route] = seq
            quality[route, event["stage"]] = (outcome, event.get("contract_check"))
        elif (outcome == "tool_response" and zero and event.get("provider") == allowed[route]
              and details <= {"provider", "cost", "effort", "latency_ms", "tokens"}):
            throttled.discard(route)
            quality[route, event["stage"]] = (outcome, None)
            if event["stage"] != "probe":
                failed.pop(route, None)
        else:
            # Start from ordinary after backoff or any ambiguous disposition.
            # An independent later pair can still establish a fresh result.
            throttled.clear()
            failed.clear()
            quality.clear()
    if pending is not None:
        return ordinary, recovery, False

    # Publish only reconciled, same-epoch observations. Cross-stage success
    # does not prove a failed tool now works. Throttling still takes priority.
    if evidence is not None:
        evidence.update(quality)
        for route in throttled:
            evidence[route, None] = ("throttled", None)

    def ranked(group):
        return tuple(sorted(group, key=lambda item: failed.get(item[0], -1)))

    # Malformed tools can move behind other ordinary choices, but remain
    # mandatory before any recovery-only disclosure. Only plain 429 skips them.
    remaining = tuple(item for item in ordinary if item[0] not in throttled)
    if not remaining and recovery:
        return ordinary, ranked(recovery), True
    return ranked(remaining or ordinary), ranked(recovery), False
