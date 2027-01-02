"""Derive claim inputs at the existing acceptance boundary. Never write approvals."""

import json
import sqlite3
import sys
from functools import lru_cache
from pathlib import Path
from threading import Lock

from .engine import require
from .ops_behavior import behavior
from .ops_connector import verify_pin
from .ops_continuity import SCOPES, receipt_sha256
from .ops_runtime import options, remote_options
from .route_change import _closed

CANCELLATION = "morgan-canceled-issue-readback"
ORDINARY = "morgan-ordinary-read-only"


def cancellation(core, subject, *, pinned=None):
    """Read original identity, sole terminal event and absence of effects atomically."""
    require(type(subject) is dict and subject.keys() == {"issue", "operation", "seq"})
    issue, operation, seq = subject["issue"], subject["operation"], subject["seq"]
    require(
        type(seq) is int
        and seq > 0
        and isinstance(issue, str)
        and isinstance(operation, str)
    )
    rows = core._read(
        """select o.body, e.seq, e.at, e.data, a.generation, e.op,
                  (select count(*) from events where seq>?)
           from operations o left join events e on e.op=? or e.seq=?
           cross join activation a
           where o.id=? and o.state='canceled'
           and not exists(select 1 from builds where operation in (?,?)) limit 2""",
        (seq, operation, seq, issue, operation, issue),
    )
    ((body, number, at, data, generation, owner, newer),) = rows
    if number is None:
        # Only the retained tail can displace this event. Never use an archive
        # to fill a hole, override a conflict or originate a new approval.
        from .ops_adapters import _read

        require(newer >= 10000 and pinned is not None)
        original = json.loads(_read(core.sources.root, "operations-cancellation.json"))
        archived, at, data = original
        require(archived == subject and isinstance(data, str))
        require(receipt_sha256({
            "behavior": behavior(CANCELLATION),
            "python": list(sys.version_info[:3]),
            "original": original,
        }) == pinned)
        number = seq
    else:
        require(owner == operation)
    op, event = json.loads(body), json.loads(data)
    require(
        number == seq
        and op["id"] == issue
        and op["op"] == operation
        and op["stage"] == "canceled"
        and type(op["attempt"]) is int
        and op["attempt"] == 0
        and op.get("owner", generation) == generation == event["generation"]
        and op["effects"] == {}
        and event["operation"] == operation
        and event["issue"] == issue
        and event["stage"] == "canceled"
        and event["outcome"] == "confirmed"
        and type(event["attempt"]) is int
        and event["attempt"] == 0
    )
    return [subject, at, data]


def ordinary(root, revision, loaded, pin):
    """Compare effective startup and authenticated listener inputs to current grants."""
    local = options(root / "operations.json", revision)
    port, remote = remote_options(
        root / "operations-remote.json", revision, local["port"]
    )
    require(loaded == (local, port, remote, pin))
    require(not {"request_tools", "draft_tools", "qualification"}.intersection(remote))
    for name in ("operations-window.json", "operations-retained.json"):
        _closed(root / name)
    # Release and sidecar manifest are checked at load. Compare actual dependency
    # identity separately so a frontend-only rebuild does not change this claim.
    return [local["origins"], local["port"], port, remote]


def inputs(name, core, subject, loaded, dependencies, *, pinned=None):
    """Also used by the private owner review to obtain a proposed baseline."""
    root = core.sources.root
    facts = {"behavior": behavior(name), "python": list(sys.version_info[:3])}
    if name == CANCELLATION:
        facts["original"] = cancellation(core, subject, pinned=pinned)
    elif name == "D27":
        facts["dependencies"] = dependencies
    else:
        pin, _, _ = verify_pin(
            root / "mcp-connector.json",
            Path.home() / ".local/lib/uif-mcp",
            dependencies,
        )
        facts["connector"] = pin
        if name == ORDINARY:
            config = core.sources._config()
            facts["scope"] = {
                key: config.get(key) for key in ("linear", "sentry", "github")
            }
            # Checkout location and the selected release move with the pair.
            git = config.get("git")
            if git is not None:
                facts["git"] = {
                    "paths": git["paths"],
                    "revisions": sorted(set(git["revisions"]) - {core.revision}),
                }
            facts["authority"] = ordinary(root, core.revision, loaded, pin)
    return facts


def observe(core, target, policy, loaded, signed, stop, dependencies):
    """Return only owner-pinned decisions and freshly computed comparisons."""
    require(
        not stop.is_set() and not core.standby and core.revision == target["revision"]
    )
    require(core.sources._target(target) == target)
    require(type(policy) is dict and policy.keys() <= SCOPES.keys())
    result = {}
    for name, entry in policy.items():
        if not isinstance(entry, dict):
            continue
        current = None
        try:
            require(
                entry.keys()
                == ({"decision", "subject"} if name == CANCELLATION else {"decision"})
            )
            if name == ORDINARY:
                require(
                    loaded is not None
                    and signed is not None
                    and signed[0] == loaded
                    and signed[1] == target
                )
            current = receipt_sha256(
                inputs(
                    name,
                    core,
                    entry.get("subject"),
                    loaded,
                    dependencies() if name != CANCELLATION else None,
                    pinned=entry["decision"]["fingerprint"] if name == CANCELLATION else None,
                )
            )
        except (
            sqlite3.Error,
            LookupError,
            RuntimeError,
            ValueError,
            OSError,
            TypeError,
            OverflowError,
        ):
            pass
        result[name] = {"decision": entry.get("decision"), "current": current}
    require(not stop.is_set())
    return result


_running = None


def verify_running(root, target, manifest):
    """Compare installed components with this invocation's loaded configuration.

    This proves local deployment only. Signed remote acceptance remains a
    separate observation in observe(), never inferred from installation.
    """
    from .ops_bundle import MAX_MANIFEST, parse_manifest
    from .ops_connector import _read, dependency_digest

    reference = _running
    grants = reference[0]() if reference and not reference[1].is_set() else None
    require(grants is not None and grants.root == root and grants.startup_target == target)
    revision = target["revision"]
    require(grants.revision == revision and grants.loaded_local["manifest"] == manifest)
    require(grants._config()["acceptance"]["target"] == target)
    bundle = Path.home() / ".local/lib/uif-operations" / revision
    files = parse_manifest(_read(bundle / "manifest.json", MAX_MANIFEST), revision, manifest)
    pin, _, _ = verify_pin(root / "mcp-connector.json", Path.home() / ".local/lib/uif-mcp",
                           dependency_digest(files))
    with grants.status_lock:
        loaded = grants.listener
        require(isinstance(loaded, tuple))
        ordinary(root, revision, loaded, pin)
        return loaded[0]["port"], loaded[1]


def bind(core, startup, stop):
    """The authenticated observation and the process target die with this core."""
    from .ops_bundle import MAX_MANIFEST, parse_manifest
    from .ops_connector import _read, dependency_digest

    grants = core.sources
    grants.status_lock = Lock()
    local = grants.loaded_local
    bundle = Path.home() / ".local/lib/uif-operations" / core.revision

    @lru_cache(maxsize=1)
    def dependencies():
        files = parse_manifest(
            _read(bundle / "manifest.json", MAX_MANIFEST),
            core.revision,
            local["manifest"],
        )
        return dependency_digest(files)

    def compare(target, policy):
        require(target == startup)
        with grants.status_lock:
            listener, status = grants.listener, grants.signed_status
        result = observe(core, target, policy, listener, status, stop, dependencies)
        with grants.status_lock:
            require(not stop.is_set())
            if ORDINARY in result and (
                listener is not grants.listener or status is not grants.signed_status
            ):
                result[ORDINARY]["current"] = None
            # A restored grant needs a fresh authenticated observation.
            if (
                status is grants.signed_status
                and result.get(ORDINARY, {}).get("current") is None
            ):
                grants.signed_status = None
        return result

    grants.continuity = compare
    grants.startup_target = dict(startup)
    import weakref

    global _running
    _running = (weakref.ref(grants), stop)


def observe_listener(grants, host, config, record):
    """Wrap the existing verified read port without introducing another probe."""
    from copy import deepcopy

    loaded = (grants.loaded_local, grants.listener, deepcopy(config), dict(record))
    with grants.status_lock:
        grants.listener = loaded
        grants.signed_status = None
    original = host.read

    def read(name, values):
        if name != "get_system_status":
            return original(name, values)
        # Serialize status reads with the comparison boundaries, never with
        # evidence collection. Keep one identity across uninterrupted successes.
        with grants.status_lock:
            if grants.listener is not loaded:
                raise PermissionError()
            previous = grants.signed_status
            grants.signed_status = None
            result = original(name, values)
            if (
                grants.listener is loaded
                and result.get("state") == "current"
                and result.get("release") == grants.revision
            ):
                grants.signed_status = previous or (loaded, grants.startup_target)
        return result

    host.read = read
