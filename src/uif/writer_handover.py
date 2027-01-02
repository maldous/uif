"""Journal-only writer handover under the stopped Runtime Delivery owner's lock."""

import fcntl
import json
import os
import re
from copy import deepcopy
from pathlib import Path
from uuid import UUID

from .engine import digest, moment, private, require, require_writer, stamp

_TABLES = frozenset(("activation", "excluded", "operations", "builds", "events"))
_HELD_FIELDS = frozenset(
    ("id", "op", "created", "stage", "attempt", "effects", "error", "failures", "retry_at")
)
_REQUEST_FIELDS = ("generation", "operation", "issue", "attempt", "request_id", "stage", "model", "endpoint")
_SETTLED_INFERENCE = frozenset(
    (
        "tool_response",
        "usage_verified",
        "inference_denied",
        "inference_interrupted",
        "throttled",
        "tool mismatch",
        "malformed tool response",
    )
)
_INFERENCE = _SETTLED_INFERENCE | {"inference_intent", "inference_uncertain", "unexpected_billing"}


def _hex(value, length):
    require(type(value) is str and len(value) == length and re.fullmatch(r"[0-9a-f]+", value))


def _uuid(value):
    require(type(value) is str and str(UUID(value)) == value)


def _identity(previous, current, handover_id, release):
    _uuid(handover_id)
    require(set(release) == {"commit", "tree", "uif.pyz"})
    for name, length in (("commit", 40), ("tree", 40), ("uif.pyz", 64)):
        _hex(release[name], length)
    old = previous["binding"]["viewer_id"]
    new = current["binding"]["viewer_id"]
    _uuid(old)
    _uuid(new)
    require(old != new and previous["selectors"]["viewer_id"] == old)
    require(all(previous["binding"][key] == value for key, value in previous["selectors"].items()))
    expected = deepcopy(previous)
    expected["selectors"]["viewer_id"] = expected["binding"]["viewer_id"] = new
    require(digest(expected) == digest(current))
    require(previous["exclusive_custody"] is True)
    intake, fence = previous.get("intake_enabled", False), previous.get("startup_fence", False)
    require(type(intake) is bool and type(fence) is bool and (not intake or fence))
    require_writer(current["binding"])
    return {
        "handover_id": handover_id,
        "release": deepcopy(release),
        "previous": digest(previous),
        "current": digest(current),
        "previous_writer": old,
        "current_writer": new,
    }


def _settled(effects):
    require(isinstance(effects, dict))
    for effect in effects.values():
        require(isinstance(effect, dict) and "observed" in effect and effect.get("prepared") is not True)
        moment(effect["observed"])


def _idle(operations, builds, events, generation):
    attempts, claims = {}, {}
    for issue, state, raw in operations:
        op = json.loads(raw)
        require(op["id"] == issue and op["stage"] == state and op["op"] not in attempts)
        _uuid(issue)
        _uuid(op["op"])
        moment(op["created"])
        require(type(op["attempt"]) is int and op["attempt"] >= 0)
        attempts[op["op"]] = op["attempt"]
        for ref, (request, proof) in op.get("receipt_claims", {}).items():
            _hex(ref, 64)
            _hex(request, 32)
            _hex(proof, 64)
            require(ref not in claims)
            claims[ref] = (op["op"], request, proof)
        require(
            not ({"inference_pending", "rollout_pending", "rollout", "admission", "building"} & op.keys())
        )
        _settled(op["effects"])
        if state == "new":
            require(
                op.keys() <= _HELD_FIELDS
                and op["error"] == "Hold"
                and op["attempt"] == 0
                and op["effects"] == {}
            )
        else:
            require(state in {"done", "canceled", "excluded"})
            require(op.get("owner", generation) == generation)
            if state == "done":
                require("done_write" in op["effects"] and "evidence" in op["effects"])
            else:
                require(
                    not (
                        {"push", "pr", "merge", "refresh_base", "evidence", "done_write"}
                        & op["effects"].keys()
                    )
                )
                require(not ({"pr", "merged", "revisions", "withdrawn"} & op.keys()))
            for revision in op.get("revisions", ()):
                _settled(
                    {
                        name: effect
                        for name, effect in revision.items()
                        if name in {"push", "refresh"} and effect is not None
                    }
                )
            for withdrawal in op.get("withdrawn", ()):
                require(withdrawal["intent"].get("prepared") is True)
                moment(withdrawal["unsent"])
    for operation, attempt, _, _ in builds:
        require(type(attempt) is int and 0 < attempt <= attempts.get(operation, 0))

    pending, issued, lookups = set(), set(), {}
    for _, _, operation, raw in events:
        row = json.loads(raw)
        outcome = row.get("outcome")
        if operation is None or (not row.get("model") and outcome not in _INFERENCE):
            continue
        require(row["request_id_source"] == "local" and row["operation"] == operation)
        key = tuple(row[field] for field in _REQUEST_FIELDS)
        if outcome == "inference_intent":
            require(key not in issued and operation in attempts and row["generation"] == generation)
            _hex(row["request_id"], 32)
            issued.add(key)
            pending.add(key)
        elif outcome in _SETTLED_INFERENCE:
            require(key in pending)
            if outcome in ("tool_response", "usage_verified"):
                require(type(row.get("cost")) is int and row["cost"] == 0)
            if outcome == "usage_verified":
                _hex(row.get("receipt"), 64)
                require(lookups.get(key) == (row["receipt"], row["generation_digest"]))
                require(claims.get(row["generation_digest"]) == (operation, row["request_id"], row["receipt"]))
            pending.remove(key)
        else:
            require(key in pending and outcome in _INFERENCE)
            if outcome == "inference_uncertain" and "lookup_digest" in row:
                _hex(row["lookup_digest"], 64)
                lookups[key] = row["lookup_digest"], row["generation_digest"]
            else:
                lookups.pop(key, None)
    require(not pending)


def _state(db, identity, *, key, tip=None):
    schema = db.execute("select type,name,tbl_name,sql from sqlite_schema order by type,name").fetchall()
    tables = {name for kind, name, _, _ in schema if kind == "table"}
    # This narrow handover has no authority to interpret other effect stores.
    require(_TABLES <= tables <= _TABLES | {"portfolio_scan"})
    require(all(kind in {"table", "index"} for kind, _, _, _ in schema))
    activation = db.execute("select key,generation,cutoff,cursor,last_sync,scans from activation").fetchall()
    require(len(activation) == 1 and activation[0][0] == key)
    _, generation, cutoff, cursor, last_sync, scans = activation[0]
    _uuid(generation)
    require(moment(cutoff) <= moment(cursor) and type(scans) is int and scans >= 0)
    rows = {
        "operations": db.execute("select id,state,body from operations order by rowid").fetchall(),
        "builds": db.execute("select operation,attempt,scope,body from builds order by rowid").fetchall(),
        "excluded": db.execute("select id from excluded order by rowid").fetchall(),
    }
    if "portfolio_scan" in tables:
        rows["portfolio_scan"] = db.execute("select * from portfolio_scan order by rowid").fetchall()
    events = db.execute("select seq,at,op,data from events order by seq").fetchall()
    if tip is None:
        tip = events[-1][0] if events else 0
    originals = [row for row in events if row[0] <= tip]
    # Reserve the transfer, successor startup, inverse, and restored startup
    # without rolling out an original event. Older unretained history requires
    # a separately reconciled migration.
    require(type(tip) is int and 0 <= tip <= 9996)
    require([row[0] for row in originals] == list(range(1, tip + 1)))
    _idle(rows["operations"], rows["builds"], originals, generation)
    preimage = digest([schema, [generation, cutoff, cursor, last_sync, scans], rows, originals])
    return dict(identity, generation=generation, event_tip=tip, preimage_sha256=preimage), events[tip:]


def snapshot(db, previous, current, *, handover_id, release):
    """Build a non-secret approval input from a consistent offline snapshot."""
    identity = _identity(previous, current, handover_id, release)
    plan, _ = _state(db, identity, key=identity["previous"])
    return plan


def _custody(journal, stopped, window_absent):
    require(stopped is True and window_absent is True and not journal.db.in_transaction)
    return _journal_custody(journal)


def _journal_custody(journal):
    private(journal.root)
    lock = journal.root / "owner.lock"
    database = journal.root / "state.db"
    private(lock)
    private(database)
    require(all(path.is_file() and path.stat().st_nlink == 1 for path in (lock, database)))
    require(os.path.samestat(lock.stat(), os.fstat(journal.lock.fileno())))
    fcntl.flock(journal.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    main = next(path for _, name, path in journal.db.execute("pragma database_list") if name == "main")
    require(Path(main).resolve(strict=True) == database.resolve(strict=True))
    return digest([[entry.st_dev, entry.st_ino] for entry in (lock.stat(), database.stat())])


def _event(plan, approval_sha256, custody):
    _hex(approval_sha256, 64)
    return {
        "stage": "configuration",
        "outcome": "linear_writer_handover",
        "generation": plan["generation"],
        "operation": None,
        "issue": None,
        "attempt": None,
        "handover_id": plan["handover_id"],
        "release": plan["release"],
        "previous": plan["previous"],
        "current": plan["current"],
        "previous_writer": plan["previous_writer"],
        "current_writer": plan["current_writer"],
        "plan_sha256": digest(plan),
        "approval_sha256": approval_sha256,
        "custody_sha256": custody,
    }


def _append(db, when, event):
    # No Journal.event pruning, callback, or commit outside the key update.
    raw = json.dumps(dict(event, at=when), sort_keys=True, allow_nan=False)
    seq = db.execute("insert into events(at,op,data) values(?,null,?)", (when, raw)).lastrowid
    return seq, when, None, raw


def _receipt(row, plan):
    return {
        "seq": row[0],
        "sha256": digest(row),
        "generation": plan["generation"],
        "handover_id": plan["handover_id"],
        "configuration": plan["current"],
    }


def _verify_event(row, event):
    when, original, raw = row[1:]
    require(original is None and raw == json.dumps(dict(event, at=when), sort_keys=True, allow_nan=False))
    moment(when)


def _change_key(db, before, after, generation):
    changed = db.execute(
        "update activation set key=? where key=? and generation=?", (after, before, generation)
    )
    require(changed.rowcount == 1)


def _validate_plan(db, previous, current, plan, key):
    identity = _identity(previous, current, plan["handover_id"], plan["release"])
    expected, suffix = _state(db, identity, key=key, tip=plan["event_tip"])
    require(digest(expected) == digest(plan))
    return suffix


def transfer(journal, previous, current, *, plan, approval_sha256, stopped, window_absent):
    """Atomically bind the existing journal to the separately approved writer."""
    with journal.writer, journal.db as db:
        custody = _custody(journal, stopped, window_absent)
        db.execute("begin immediate")
        require(journal.key in (plan["previous"], plan["current"]))
        require(journal.generation == plan["generation"])
        suffix = _validate_plan(db, previous, current, plan, journal.key)
        event = _event(plan, approval_sha256, custody)
        if journal.key == plan["previous"]:
            require(not suffix)
            _change_key(db, plan["previous"], plan["current"], plan["generation"])
            row = _append(db, stamp(), event)
        else:
            # An interrupted caller can reopen under the new settings and
            # read back the identical transfer before any successor event.
            require(len(suffix) == 1 and suffix[0][0] == plan["event_tip"] + 1)
            row = suffix[0]
            _verify_event(row, event)
    journal.key = plan["current"]
    return _receipt(row, plan)


def startup_witness(db, seq, invocation):
    """Bind an independently verified closed invocation to its exact journal row."""
    _hex(invocation, 32)
    row = db.execute("select seq,at,op,data from events where seq=?", (seq,)).fetchone()
    require(row is not None and row[2] is None)
    event = json.loads(row[3])
    require(event["stage"] == "startup" and invocation != "0" * 32 and event.get("invocation") == invocation)
    return {"seq": row[0], "sha256": digest(row), "invocation": invocation}


def _verify_startup(db, row, startup, transfer_row, plan, current):
    require(type(startup["seq"]) is int and startup["seq"] == transfer_row[0] + 1)
    require(startup_witness(db, row[0], startup["invocation"]) == startup)
    seen = json.loads(row[3])
    require(seen["at"] == row[1] and moment(transfer_row[1]) <= moment(row[1]))
    require(seen["generation"] == plan["generation"] and seen["operation"] is None)
    require(type(seen["pid"]) is int and seen["pid"] > 0)
    require(all(seen["source"][key] == value for key, value in plan["release"].items()))
    if current.get("intake_enabled", False) is False:
        require(seen["outcome"] == "standby" and "admission" not in seen)
    else:
        require(seen["outcome"] == "running" and seen["admission"] == "fenced")


def _verify_inverse_prefix(db, prefix, plan, transfer_receipt, startup, current, custody):
    require(len(prefix) == (1 if startup is None else 2))
    row = prefix[0]
    require(row[0] == plan["event_tip"] + 1 and _receipt(row, plan) == transfer_receipt)
    forward = json.loads(row[3])
    _verify_event(row, _event(plan, forward["approval_sha256"], custody))
    if startup is not None:
        _verify_startup(db, prefix[1], startup, row, plan, current)


def _inverse_event(plan, transfer_receipt, startup, approval_sha256, custody):
    _hex(approval_sha256, 64)
    return {
        "stage": "configuration",
        "outcome": "linear_writer_handover_inverse",
        "operation": None,
        "issue": None,
        "attempt": None,
        "generation": plan["generation"],
        "handover_id": plan["handover_id"],
        "release": plan["release"],
        "previous": plan["current"],
        "current": plan["previous"],
        "previous_writer": plan["current_writer"],
        "current_writer": plan["previous_writer"],
        "plan_sha256": digest(plan),
        "approval_sha256": approval_sha256,
        "custody_sha256": custody,
        "original": transfer_receipt,
        "closed_startup": startup,
    }


def inverse(
    journal, previous, current, *, plan, transfer_receipt, startup, approval_sha256, stopped, window_absent
):
    """Reverse the same transfer only before successor effects, under stopped custody."""
    with journal.writer, journal.db as db:
        custody = _custody(journal, stopped, window_absent)
        db.execute("begin immediate")
        require(journal.key == plan["current"] and journal.generation == plan["generation"])
        suffix = _validate_plan(db, previous, current, plan, journal.key)
        _verify_inverse_prefix(db, suffix, plan, transfer_receipt, startup, current, custody)
        event = _inverse_event(plan, transfer_receipt, startup, approval_sha256, custody)
        _change_key(db, plan["current"], plan["previous"], plan["generation"])
        restored = _append(db, stamp(), event)
    journal.key = plan["previous"]
    return dict(_receipt(restored, plan), configuration=journal.key)


def inverse_readback(
    journal, previous, current, *, plan, transfer_receipt, startup, approval_sha256, stopped, window_absent
):
    """Recover an inverse receipt under restored settings before any further events."""
    with journal.writer, journal.db as db:
        custody = _custody(journal, stopped, window_absent)
        db.execute("begin")
        require(journal.key == plan["previous"] and journal.generation == plan["generation"])
        suffix = _validate_plan(db, previous, current, plan, journal.key)
        _verify_inverse_prefix(db, suffix[:-1], plan, transfer_receipt, startup, current, custody)
        row = suffix[-1]
        require(row[0] == plan["event_tip"] + len(suffix))
        _verify_event(row, _inverse_event(plan, transfer_receipt, startup, approval_sha256, custody))
    return dict(_receipt(row, plan), configuration=plan["previous"])
