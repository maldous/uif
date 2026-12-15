"""Local operator view of runtime provider observations, not dispatch proof."""

import asyncio
from .stokowski_diagnostics import record_diagnostic
import heapq
import json
from math import isfinite
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import time

from .quota_handoff import FRESH_SECONDS

_DIRECTORY = Path("/run/uif1374-native-recovery")
_FILENAME = "provider-roster.json"
_UNIT = "stokowski-foo.service"
_SCHEMA = "uif.foo-local-roster/1"
_SIZE = 96 * 1024
_ROWS = 128
_ROLES = frozenset({"assess", "author", "review"})
_SAFE_LABEL = re.compile(r"[A-Za-z0-9@][A-Za-z0-9@./_:-]{0,191}")
_ID = re.compile(r"[0-9a-f]{32}")
_READER_STATES = frozenset({
    "not-observed", "reader-quarantined", "reader-timeout", "reader-throttled",
    "reader-unavailable", "reader-unmounted", "evidence-missing", "observed",
})
_DYNAMIC_READER_ROLE = re.compile(
    r"^dynamic-(?:(?:stock-codex-)?(?P<stock>assess|author)-|"
    r"(?P<review>review)-|[a-z0-9][a-z0-9-]{0,63}-(?P<author>author)-)"
    r"[a-z0-9][a-z0-9-]{0,191}$"
)


def _time(value):
    return type(value) in (int, float) and isfinite(value) and value >= 0


def _label(value):
    if type(value) is str and _SAFE_LABEL.fullmatch(value):
        return value
    return None


def _dynamic_reader_rows(discovery):
    """Project only enrolled dynamic reader state, never its route or evidence.

    Dynamic Source rows say whether an owner has accepted qualified models.
    They deliberately cannot distinguish an empty qualified response from a
    reader timeout.  The discovery lifecycle already has that cached reader
    state.  This projection exposes only its finite status and the public role
    encoded by an enrolled dynamic diagnostic name.  It neither calls the
    reader nor lets the diagnostic become a route, reservation, or selector.
    """
    rows = set()
    for adapter in discovery.diagnostics:
        match = _DYNAMIC_READER_ROLE.fullmatch(adapter.route_id)
        if match is None:
            continue
        role = match.group("stock") or match.group("review") or match.group("author")
        if role not in _ROLES:
            continue
        state = ("reader-unmounted" if adapter.read is None
                 else discovery._state.get(adapter.route_id, "not-observed"))
        rows.add((role, state if state in _READER_STATES else "not-observed"))
    return tuple({"role": role, "source": "dynamic-reader", "reader_status": state}
                 for role, state in sorted(rows))


def _rows(roster, discovery, reserved_ids, *, now):
    def row(identity, role, model, source, state, reason, until=None):
        return {"provider": _label(identity.provider), "client": _label(identity.client),
                "model": _label(model), "role": role, "source": source, "state": state,
                "reason": reason, "valid_until": until}

    fixed_ids = reserved_ids | {a.route.route_id for a in discovery.adapters}
    states = dict(discovery.status())
    for adapter in discovery.adapters:
        route = adapter.route
        status = states.get(route.route_id)
        reason = status if status in _READER_STATES else "not-observed"
        until = None
        if reason == "observed":
            seen = discovery._observation_at.get(route.route_id)
            if _time(seen) and seen <= now < seen + FRESH_SECONDS:
                until = seen + FRESH_SECONDS
                state, reason = "observed", "per-attempt-eligibility-unchecked"
            else:
                state, reason = "held", "observation-stale"
        else:
            state = "held"
        for role in sorted(route.roles & _ROLES):
            yield row(route, role, route.model, "installed-reader", state, reason, until)

    current = roster._current()
    for binding, source in roster._sources.items():
        snapshot = roster._snapshots.get(binding)
        if snapshot is None:
            for role in sorted(binding.roles & _ROLES):
                yield row(binding, role, None, "dynamic-source", "held", "not-observed")
            continue
        observed, until, offers = snapshot
        fresh = observed <= now < until
        covered = set()
        for key, offer in offers.items():
            expires = min(until, offer.expires_at or until)
            live = current.get(key)
            if not fresh or now >= expires:
                state, reason = "held", "observation-stale"
            elif key in fixed_ids or live is None or live[0] is not source or live[1] is not offer:
                state, reason = "held", "route-id-collision"
            else:
                state, reason = "fresh-roster-candidate", "per-attempt-eligibility-unchecked"
            for role in sorted(offer.route.roles & _ROLES):
                covered.add(role)
                yield row(offer.route, role, offer.route.model, "dynamic-source", state, reason, expires)
        for role in sorted((binding.roles & _ROLES) - covered):
            reason = "no-qualified-models" if fresh else "observation-stale"
            yield row(binding, role, None, "dynamic-source", "held", reason, until)


def snapshot(roster, discovery, reserved_ids, *, invocation_id, pid):
    """Use only the installed runtime's cached observations and exact roster rows."""
    now = roster.clock()
    if not _time(now):
        raise ValueError("Unavailable roster clock")
    total = 0

    def counted(*, count):
        nonlocal total
        for row in _rows(roster, discovery, reserved_ids, now=now):
            if count:
                total += 1
            yield row

    # These bounded scans use cached observations only and never trigger readers.
    # Preserve the original 64-per-role limits when Review has no observations.
    # When Review appears, divide the same total bound fairly between all three.
    def sort_key(row):
        return (row["provider"] or "", row["client"] or "", row["model"] or "", row["source"],
                row["state"], row["reason"], row["valid_until"] if _time(row["valid_until"]) else -1)
    roles = sorted(_ROLES)
    candidates = {
        role: heapq.nsmallest(_ROWS,
            (row for row in counted(count=index == 0) if row["role"] == role), key=sort_key)
        for index, role in enumerate(roles)
    }
    rows = []
    for index, role in enumerate(roles):
        if candidates["review"]:
            quota = _ROWS // len(roles) + (index < _ROWS % len(roles))
        else:
            quota = _ROWS // 2
        rows.extend(candidates[role][:quota])
    return {"schema": _SCHEMA, "pid": pid, "invocation_id": invocation_id,
            "snapshot_at": now, "per_attempt_checked": False,
            "truncated": total > len(rows), "routes": rows,
            "dynamic_readers": _dynamic_reader_rows(discovery)}


def _directory_fd():
    fd = os.open(_DIRECTORY, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    if stat.S_IMODE(os.fstat(fd).st_mode) != 0o700:
        os.close(fd)
        raise PermissionError("Roster directory is not private")
    return fd


def _publish(payload):
    data = (json.dumps(payload, allow_nan=False, sort_keys=True) + "\n").encode()
    if len(data) > _SIZE:
        raise ValueError("Roster observation exceeds readback bound")
    fd = _directory_fd()
    tmp = ".provider-roster-" + secrets.token_hex(12)
    try:
        if os.fstat(fd).st_uid != os.geteuid():
            raise PermissionError("Roster directory belongs to another identity")
        out = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                      0o600, dir_fd=fd)
        try:
            with os.fdopen(out, "wb") as stream:
                stream.write(data)
            os.replace(tmp, _FILENAME, src_dir_fd=fd, dst_dir_fd=fd)
        finally:
            try:
                os.unlink(tmp, dir_fd=fd)
            except FileNotFoundError:
                pass
    finally:
        os.close(fd)


def bind_local_roster_readback(roster, discovery, reserved_ids):
    """Enable on the selected Foo service only; observation failures stay inert."""
    invocation = os.environ.get("INVOCATION_ID", "")
    if os.environ.get("RUNTIME_DIRECTORY") != str(_DIRECTORY) or not _ID.fullmatch(invocation):
        return
    pending = False

    def emit():
        nonlocal pending
        pending = False
        try:
            if discovery.active:
                _publish(snapshot(roster, discovery, reserved_ids,
                                  invocation_id=invocation, pid=os.getpid()))
        except Exception:
            pass  # The observer owns neither startup nor dispatch.

    def notice():
        nonlocal pending
        try:
            if not pending:
                asyncio.get_running_loop().call_soon(emit)
                pending = True
        except RuntimeError:
            pass  # Startup is permitted before the Native event loop exists.

    roster._roster_notice = discovery._roster_notice = notice


def _unit_identity():
    raw = subprocess.check_output(
        ["/usr/bin/systemctl", "show", _UNIT, "-p", "MainPID", "-p", "InvocationID"],
        text=True, timeout=3,
    )
    fields = dict(line.split("=", 1) for line in raw.splitlines())
    return int(fields["MainPID"]), fields["InvocationID"]


def _read():
    parent = _directory_fd()
    try:
        fd = os.open(_FILENAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK,
                     dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
                    or info.st_uid != os.fstat(parent).st_uid or info.st_size > _SIZE):
                raise ValueError("Roster observation is not private and bounded")
            data = stream.read(_SIZE + 1)
    finally:
        os.close(parent)
    if len(data) > _SIZE:
        raise ValueError("Roster observation exceeds readback bound")
    return json.loads(data)


def read_live(*, now):
    first = _unit_identity()
    result = _read()
    if (first != _unit_identity() or first[0] <= 0 or result.get("schema") != _SCHEMA
            or (result.get("pid"), result.get("invocation_id")) != first):
        raise ValueError("Observation does not belong to the current Native service")
    observed = result["snapshot_at"]
    if not _time(observed) or not _time(now) or observed > now:
        raise ValueError("Observation time is not valid")
    age = now - observed
    for row in result["routes"]:
        until = row["valid_until"]
        if (row["state"] != "held" and (age >= FRESH_SECONDS or not _time(until) or now >= until)):
            row["state"], row["reason"] = "held", "observation-stale"
    result["snapshot_age_seconds"] = round(age, 3)
    return result


def record_refresh(key, status, started, result):
    try:
        matched = _DYNAMIC_READER_ROLE.fullmatch(key)
        if matched is None:
            return
        role = matched.group("stock") or matched.group("review") or matched.group("author")
        if status=="observed":
            count = result.get("qualified_models") if type(result) is dict else None
            empty = type(count) is int and count == 0
            outcome,reason = ("empty","empty_qualification") if empty else ("observed","reader_observed")
        elif status in _READER_STATES:
            outcome = "timeout" if status=="reader-timeout" else "unavailable"
            reason = status.replace("-","_")
        else:
            return
        record_diagnostic(role,"refresh",outcome,reason,started)
    except Exception:
        return


if __name__ == "__main__":
    try:
        print(json.dumps(read_live(now=time.time()), sort_keys=True))
    except (OSError, TypeError, ValueError, AttributeError, KeyError, subprocess.SubprocessError):
        raise SystemExit("Live Foo roster observation unavailable") from None
