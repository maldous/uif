"""Read an existing Control admission for the enrolled Foo root publisher."""
from dataclasses import asdict, dataclass, fields
from hashlib import sha256
import os
from pathlib import Path
import re
import socket
import struct
import subprocess

from .effect_authority import SourcePin, pinned_sha
from .handoff_store import decode, digest, require, wire
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.ordinary_control_inputs import _scope
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _peer_equals, _read_deadline
from .stokowski_cloudflare.remote_authority import NativeAssignment
from .stokowski_control_writable_provision import ReviewedWritableControlPlan
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission

SCHEMA = "uif.foo-control-admission-publication-read/1"
_LIMIT = 65536


@dataclass(frozen=True)
class ControlProcessIdentity:
    pid: int
    invocation: str

    def __post_init__(self):
        require(type(self.pid) is int and self.pid > 0 and type(self.invocation) is str
                and re.fullmatch(r"[0-9a-f]{32}", self.invocation), "foo_admission_control_process")


def bind_control_systemd_identity(unit):
    """Observe the active incarnation of the enrolled Control service."""
    require(type(unit) is str and re.fullmatch(r"[A-Za-z0-9_.@-]+[.]service", unit)
            and not unit.startswith("-"), "foo_admission_control_unit")

    def observe():
        result = subprocess.check_output(
            ["/usr/bin/systemctl", "show", unit, "-p", "MainPID", "-p", "InvocationID", "-p", "ActiveState"],
            text=True, timeout=5, stdin=subprocess.DEVNULL)
        rows = [line.split("=", 1) for line in result.splitlines()]
        require(len(rows) == 3 and all(len(row) == 2 for row in rows),
                "foo_admission_control_process")
        observed = dict(rows)
        require(set(observed) == {"MainPID", "InvocationID", "ActiveState"}
                and observed["ActiveState"] == "active"
                and re.fullmatch(r"[1-9][0-9]*", observed["MainPID"]),
                "foo_admission_control_process")
        return ControlProcessIdentity(int(observed["MainPID"]), observed["InvocationID"])

    return observe


def _request(release, hint):
    require(type(hint) is OrdinaryAdmissionCandidate and hint.project == "UIF",
            "foo_admission_publication_locator")
    return wire({"schema": SCHEMA, "release_sha256": release, "hint": asdict(hint)})


def _document(admission, hint):
    require(type(admission) is WritableNativeAuthorAdmission
            and (admission.project, admission.assignment.scope.key.issue_id, admission.assignment.scope_sha256)
            == (hint.project, hint.issue_id, hint.scope_sha256), "foo_admission_publication_scope")
    return asdict(admission) | {"workspace": str(admission.workspace)}


def _parse(document, hint, *, retained=False):
    require(type(document) is dict and set(document) == {f.name for f in fields(WritableNativeAuthorAdmission)},
            "foo_admission_publication_shape")
    data = dict(document)
    assignment = dict(data["assignment"])
    if assignment["previous"] is not None:
        require(retained is True, "foo_admission_publication_predecessor")
        from .stokowski_cloudflare.remote_authority import _lease
        assignment["previous"] = _lease(assignment["previous"])
    assignment.update(scope=_scope(assignment["scope"]), source=SourcePin(**assignment["source"]),
                      attempts=tuple(assignment["attempts"]))
    data.update(assignment=NativeAssignment(**assignment), workspace=Path(data["workspace"]),
                workspace_directory=tuple(data["workspace_directory"]), approved_paths=tuple(data["approved_paths"]))
    admission = WritableNativeAuthorAdmission(**data)
    require(wire(_document(admission, hint)) == wire(document), "foo_admission_publication_shape")
    return admission


def bind_control_publication_read(*, control_uid, release_sha256, read_approved_plan, read_original, timeout=10):
    """Serve one locator-only read, on the existing enrolled Control socket."""
    release = pinned_sha(release_sha256)
    require(type(control_uid) is int and control_uid > 0 and callable(read_approved_plan)
            and callable(read_original) and type(timeout) is int and 1 <= timeout <= 60,
            "foo_admission_publication_binding")

    def serve(connection):
        with connection:
            require(os.geteuid() == control_uid and connection.family == socket.AF_UNIX
                    and connection.type == socket.SOCK_STREAM, "foo_admission_publication_role")
            _peer_equals(connection, 0)
            raw = _read_deadline(connection, timeout, limit=_LIMIT)
            packet = decode(raw, limit=_LIMIT)
            require(type(packet) is dict and set(packet) == {"schema", "release_sha256", "hint"},
                    "foo_admission_publication_request")
            hint = OrdinaryAdmissionCandidate(**packet["hint"])
            require(raw == _request(release, hint), "foo_admission_publication_request")
            plan = read_approved_plan(hint)
            require(type(plan) is ReviewedWritableControlPlan, "foo_admission_publication_approved_plan")
            readback = read_original(hint, plan)
            require(read_approved_plan(hint) == plan, "foo_admission_publication_plan_changed")
            reply = wire({"schema": SCHEMA, "request_sha256": sha256(raw).hexdigest(),
                          "plan_sha256": digest(plan.proof()), "admission": _document(readback, hint)})
            require(len(reply) <= _LIMIT, "foo_admission_publication_size")
            connection.sendall(reply)

    return serve


# Control revalidates the original grant, current issue and Native placement.
# Its individual fresh-evidence reads can each take 25 seconds. Allow the
# existing bounded client maximum without extending server ingress deadlines.
def bind_foo_publication_control_client(*, endpoint, release_sha256, observe_control_process, timeout=60):
    """The root publisher checks the specific active Control process before and after."""
    release = pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and endpoint.uid > 0 and callable(observe_control_process)
            and type(timeout) is int and 1 <= timeout <= 60, "foo_admission_publication_binding")

    def read(hint, approved):
        require(os.getresuid() == (0, 0, 0) and type(approved) is ReviewedWritableControlPlan,
                "foo_admission_publication_role")
        before = observe_control_process()
        require(type(before) is ControlProcessIdentity, "foo_admission_control_process")
        sent = _request(release, hint)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(timeout)
            connection.connect(str(endpoint.path))
            pid, uid, _ = struct.unpack("iII", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            require((pid, uid) == (before.pid, endpoint.uid), "foo_admission_control_peer")
            connection.sendall(sent)
            connection.shutdown(socket.SHUT_WR)
            raw = _read_deadline(connection, timeout, limit=_LIMIT)
        require(observe_control_process() == before, "foo_admission_control_changed")
        packet = decode(raw, limit=_LIMIT)
        require(type(packet) is dict and set(packet) == {"schema", "request_sha256", "plan_sha256", "admission"}
                and packet["schema"] == SCHEMA and packet["request_sha256"] == sha256(sent).hexdigest()
                and packet["plan_sha256"] == digest(approved.proof()) and raw == wire(packet),
                "foo_admission_publication_reply")
        return _parse(packet["admission"], hint)

    return read
