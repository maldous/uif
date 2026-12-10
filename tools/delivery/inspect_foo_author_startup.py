#!/usr/bin/env python3
"""Report Foo Author's installed pins and socket nodes without starting it.

This is an operator observation, not an installer gate or a live attestation.
It never imports the launcher or owner site, reads provider credentials or
attempt records, opens a socket, or requests a model. A socket node is not
evidence of a listener's identity, and matching pins are not enrollment.
"""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import stat

SELECTOR_SCHEMA = "uif.stokowski-commissioned-normal/1"
SITE_DIR = Path("venv/lib/python3.12/site-packages/uif")
SITE = "ordinary_author_runtime_site.py"
BRIDGE = "stokowski_foo_author_runtime.py"
PIN = re.compile("[0-9a-f]{64}")
SOCKETS = {
    "native_author_root": "native/author-original-root.sock",
    "native_author_control": "native/author-original-control.sock",
    "control_author_settlement": "control/author-settlement.sock",
}
SOURCE_MAX = 131072


def _read(path, limit, owner):
    """Bound the read and refuse unsafe final-component file types."""
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        first = os.fstat(stream.fileno())
        if (not stat.S_ISREG(first.st_mode) or first.st_uid != owner
                or first.st_mode & 0o022 or not 0 < first.st_size <= limit):
            raise ValueError("Unsafe or oversized local member")
        data = stream.read(limit + 1)
        last = os.fstat(stream.fileno())
        if (len(data) != first.st_size or first.st_mtime_ns != last.st_mtime_ns
                or first.st_ctime_ns != last.st_ctime_ns):
            raise ValueError("Local member changed while reading")
        return data


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate selection field")
        result[key] = value
    return result


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _sha(value):
    return type(value) is str and PIN.fullmatch(value) is not None


def _literal(node):
    if not isinstance(node, ast.Constant) or (node.value is not None and not _sha(node.value)):
        raise ValueError("Unknown launcher pin")
    return node.value


def _author_pins(launcher):
    site = []
    bridge = []
    for node in ast.walk(ast.parse(launcher)):
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "_author_site_pin"):
            site.append(_literal(node.value))
        if (isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], ast.NotEq)
                and ast.unparse(node.left) == "_CHash.sha256(_CRaw(_bridge_path, 131072)).hexdigest()"):
            bridge.append(_literal(node.comparators[0]))
    if len(site) != 1 or len(bridge) != 1 or (site[0] is None) != (bridge[0] is None):
        raise ValueError("Unknown or inconsistent Author launcher shape")
    return site[0], bridge[0]


def _member(path, expected, owner, *, site_contract=False):
    try:
        data = _read(path, SOURCE_MAX, owner)
        if site_contract:
            candidates = [item for item in ast.parse(data).body
                          if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                          and item.name == "build_author_ports"]
            if len(candidates) != 1 or not isinstance(candidates[0], ast.FunctionDef):
                return "owner-contract-missing"
    except FileNotFoundError:
        return "absent"
    except (OSError, SyntaxError, ValueError):
        return "unreadable-or-unsafe"
    if expected is None:
        return "present-unpinned"
    return "pin-matched" if _digest(data) == expected else "pin-mismatch"


def _socket_node(path):
    try:
        return "socket-node" if stat.S_ISSOCK(path.lstat().st_mode) else "not-socket"
    except FileNotFoundError:
        return "absent"
    except OSError:
        return "unreadable"


def inspect(*, stage, maintenance, selection, runtime, owner=0):
    """Produce an observation without validating or using any issue or route."""
    report = {
        "schema": "uif.foo-author-startup-observation/1",
        "selection": "unverified",
        "startup": "unknown",
        "owner_site": "unchecked",
        "bridge": "unchecked",
        "socket_nodes": {name: _socket_node(runtime / path) for name, path in SOCKETS.items()},
        "provider_enrollment": "not-checked",
        "attempt_writable_grant": "not-checked",
    }
    try:
        selected = json.loads(_read(selection, 16384, owner), object_pairs_hook=_unique_object)
        launcher = _read(stage / "launch.py", 4 * 1024 * 1024, owner)
        if (type(selected) is not dict or selected.get("schema") != SELECTOR_SCHEMA
                or selected.get("unit") != "stokowski-foo.service" or selected.get("mode") != "normal"
                or selected.get("stage") != str(stage)
                or selected.get("launcher_sha256") != _digest(launcher)):
            return report
        report["selection"] = "launcher-pin-matched"
        site, bridge = _author_pins(launcher)
    except (OSError, ValueError, TypeError, SyntaxError, RecursionError):
        return report
    report["owner_site"] = _member(maintenance / SITE, site, owner, site_contract=True)
    report["bridge"] = _member(stage / SITE_DIR / BRIDGE, bridge, owner)
    if site is None:
        report["startup"] = "unarmed"
    elif report["owner_site"] == report["bridge"] == "pin-matched":
        report["startup"] = "pins-matched-not-live-verified"
    else:
        report["startup"] = "pinned-material-incomplete"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("stage", "maintenance", "selection", "runtime"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(inspect(**vars(args)), sort_keys=True))


if __name__ == "__main__":
    main()
