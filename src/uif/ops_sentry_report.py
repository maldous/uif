"""Explicit, opt-in redacted agent outcomes from the existing UIF owner shell."""

import argparse
import json
import os
import re
import stat
from pathlib import Path
from uuid import UUID

from .observability import _DSN, envelope, owner_budget, send_bounded, submit
from .ops_controls import private_file

_CHECKS = ("tool", "source", "test", "deployment", "operations", "integration")
_OUTCOMES = ("healthy", "failed", "timed_out", "permission_denied", "unavailable")
_ENVIRONMENTS = ("production", "staging", "preview", "development", "test", "qa")
_ID = re.compile(r"[1-9][0-9]{0,19}")
_REVISION = re.compile(r"[0-9a-f]{40}")


def _uuid(value):
    if type(value) is not str or str(UUID(value)) != value:
        raise ValueError("Expected a canonical UUID")
    return value


def _read(path, limit):
    with os.fdopen(private_file(path, os.O_RDONLY), "rb") as stream:
        data = stream.read(limit + 1)
    if not 0 < len(data) <= limit:
        raise ValueError("Invalid private Sentry grant size")
    return data


def _binding(directory, project, component):
    info = directory.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        raise PermissionError("Private UIF configuration custody required")
    data = json.loads(_read(directory / "sentry-agent-reporting.json", 16384))
    if (
        not isinstance(data, dict)
        or set(data) != {"projects"}
        or not isinstance(data["projects"], dict)
    ):
        raise ValueError("Invalid Sentry agent grant")
    components = data["projects"].get(_uuid(project), {})
    if not isinstance(components, dict) or not _ID.fullmatch(component):
        raise ValueError("Invalid Sentry agent project scope")
    route = components.get(component)
    if route is None:
        raise PermissionError("No authorized Sentry agent route")
    if (
        not isinstance(route, dict)
        or set(route)
        != {"organization", "release", "environment", "checks", "qualification"}
        or type(route["organization"]) is not str
        or not _ID.fullmatch(route["organization"])
        or type(route["release"]) is not str
        or not _REVISION.fullmatch(route["release"])
        or route["environment"] not in _ENVIRONMENTS
        or not isinstance(route["checks"], list)
        or not 0 < len(route["checks"]) <= len(_CHECKS)
        or any(check not in _CHECKS for check in route["checks"])
        or type(route["qualification"]) is not bool
    ):
        raise ValueError("Invalid Sentry agent route")
    return route


def report(
    directory,
    budget,
    *,
    project,
    component,
    check,
    outcome,
    operation=None,
    transport=submit,
):
    if check not in _CHECKS + ("qualification",) or outcome not in _OUTCOMES + (
        "controlled_test",
    ):
        raise ValueError("Unsupported Sentry outcome")
    qualification = check == "qualification"
    if qualification != (outcome == "controlled_test") or (
        qualification and operation is not None
    ):
        raise ValueError("Invalid Sentry qualification request")
    if operation is not None:
        _uuid(operation)
    try:
        route = _binding(directory, project, component)
    except FileNotFoundError:
        return {"state": "disabled"}
    allowed = route["qualification"] if qualification else check in route["checks"]
    if not allowed:
        return {"state": "denied"}
    if outcome == "healthy":
        return {"state": "healthy"}
    path = directory / f"sentry-agent-{component}.dsn"
    try:
        credential = _read(path, 512)
        dsn = credential.decode("ascii").strip()
    except FileNotFoundError:
        return {"state": "disabled"}
    match = _DSN.fullmatch(dsn)
    if not match or (
        match[3] != component
        or match[2].split(".", 1)[0] != "o" + route["organization"]
    ):
        return {"state": "denied"}
    environment = "test" if qualification else route["environment"]
    body = envelope(
        route["release"], check, outcome, operation, environment, component="agent_cli"
    )

    def authorized():
        try:
            return (
                _binding(directory, project, component) == route
                and _read(path, 512) == credential
            )
        except (OSError, TypeError, ValueError):
            return False

    return send_bounded(
        match.groups(),
        body,
        budget,
        f"uif:agent_cli:{check}:{outcome}",
        qualification=qualification,
        transport=transport,
        authorized=authorized,
    )


def main():
    parser = argparse.ArgumentParser(
        description="Report an allowlisted UIF agent check outcome to an approved Sentry project."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    result = commands.add_parser("result")
    qualify = commands.add_parser("qualification")
    for command in (result, qualify):
        command.add_argument(
            "--project", required=True, help="Exact Linear project UUID"
        )
        command.add_argument(
            "--component", required=True, help="Exact numeric Sentry project ID"
        )
    result.add_argument("--check", required=True, choices=_CHECKS)
    result.add_argument("--outcome", required=True, choices=_OUTCOMES)
    result.add_argument(
        "--operation", help="Original operation UUID, sent only as a correlation digest"
    )
    args = parser.parse_args()
    if os.getuid() == 0:
        return {"state": "denied"}
    qualification = args.command == "qualification"
    try:
        receipt = report(
            Path.home() / ".config/uif",
            owner_budget(),
            project=args.project,
            component=args.component,
            check="qualification" if qualification else args.check,
            outcome="controlled_test" if qualification else args.outcome,
            operation=None if qualification else args.operation,
        )
    except (OSError, TypeError, ValueError):
        receipt = {"state": "denied"}
    return receipt


if __name__ == "__main__":
    print(json.dumps(main(), separators=(",", ":")))
