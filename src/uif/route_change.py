"""Append approved routes to a stopped, fenced enrollment or undo that exact change."""

import json
import subprocess
from datetime import timedelta

from .engine import Hold, digest, moment, require, require_writer, stamp
from .worker import _approved_routes
from .writer_handover import (
    _append, _change_key, _hex, _journal_custody, _state, _verify_event, _verify_startup,
)


def _stopped():
    expected = dict(ActiveState="inactive", SubState="dead", MainPID="0", ControlPID="0", Job="")
    rows = subprocess.run(
        ["/usr/bin/systemctl", "--user", "show", "--all", "uif.service", "-p", ",".join(expected)],
        check=True, capture_output=True, text=True, timeout=15,
    ).stdout.splitlines()
    require(len(rows) == len(expected) and dict(row.split("=", 1) for row in rows) == expected)


def _closed(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return
    raise Hold("An owner window is present")


def _inverse_tip(db):
    recent = [json.loads(raw) for raw, in db.execute(
        "select data from events order by seq desc limit 2"
    )]
    if recent and recent[0].get("stage") == "startup":
        startup = recent.pop(0)
        require(startup["outcome"] == "running" and startup.get("admission") == "fenced")
    require(recent and recent[0].get("outcome") == "routes_added")
    return recent[0]["event_tip"]


def change(journal, previous, current, window, verify, *, release, before_commit, startup=None):
    """Only a new route suffix can change. Reuse the existing stopped journal checks."""
    require(previous.get("exclusive_custody") is True and previous.get("intake_enabled") is True
            and previous.get("startup_fence") is True and not previous.get("service_release"))
    require_writer(current["binding"])
    require(journal.key == digest(previous))
    for field, size in (("commit", 40), ("tree", 40), ("uif.pyz", 64)):
        _hex(release[field], size)
    names = ("routes", "inference_routes")
    require(digest({k: v for k, v in previous.items() if k not in names})
            == digest({k: v for k, v in current.items() if k not in names}))
    if previous.get("inference_routes") == current.get("inference_routes") == "live":
        names = ("routes",)
    for settings in (previous, current):
        if "inference_routes" in names and "inference_routes" in settings:
            _approved_routes(settings["inference_routes"])
    changes = [(previous.get(name, []), current.get(name, [])) for name in names]
    adding = any(len(new) > len(old) for old, new in changes)
    require(adding or any(len(old) > len(new) for old, new in changes))
    for old, new in changes:
        prefix, total = (old, new) if adding else (new, old)
        require(digest(prefix) == digest(total[:len(prefix)]))
    before, after = changes[0]
    _closed(window)
    _stopped()
    require(not journal.db.in_transaction)
    custody = _journal_custody(journal)
    if adding:
        require(startup is None)
        # Do not consult any remote system if originals are unresolved. Check
        # the identical snapshot again under the final write transaction.
        baseline, _ = _state(journal.db, {}, key=journal.key)
        # Linear's HTTP clock resolves whole seconds. Reject a backdated cutover.
        earliest = moment(verify()) + timedelta(seconds=1)
        require(all(moment(row["admit_after"]) >= earliest for row in after[len(before):]))
    new = digest(current)
    with journal.writer, journal.db as db:
        db.execute("begin immediate")
        tip = None if adding else _inverse_tip(db)
        snapshot, suffix = _state(db, {}, key=journal.key, tip=tip)
        require(snapshot["generation"] == journal.generation)
        event = dict(snapshot, stage="configuration", operation=None, issue=None, attempt=None,
                     release=release, custody_sha256=custody)
        if adding:
            require(snapshot == baseline)
        else:
            # Only the forward event and at most one fenced startup may follow
            # the exact preimage. No scans, edited originals or later effects.
            require(len(suffix) == (1 if startup is None else 2) and suffix[0][0] == tip + 1)
            _verify_event(suffix[0], dict(event, outcome="routes_added", previous=new, current=journal.key))
            if startup is not None:
                _verify_startup(db, suffix[1], startup, suffix[0], event, previous)
                event["startup"] = startup
        _stopped()
        require(_journal_custody(journal) == custody)
        before_commit()
        _closed(window)
        _change_key(db, journal.key, new, journal.generation)
        receipt = _append(db, stamp(), dict(event, previous=journal.key, current=new,
                                            outcome="routes_added" if adding else "routes_reversed"))
    journal.key = new
    return dict(generation=journal.generation, configuration=new, additional_routes=len(after),
                sequence=receipt[0], sha256=digest(receipt))
