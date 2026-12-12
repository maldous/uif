"""Bounded authenticated IPC for read-only restarted Native Publish evidence."""
from dataclasses import asdict
import os
import socket

from .effect_authority import pinned_sha
from .handoff_store import decode, digest, require, wire
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _peer_equals, _read_deadline
from .stokowski_cloudflare.shared_admission import NativeClaim
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity
from .stokowski_foo_restarted_publish_readback import ExpectedRestart

_SCHEMA = "uif.foo-restarted-publish-readback/1"
_LIMIT = 4096


def _request(installation, expected):
    require(type(expected) is ExpectedRestart, "restarted_publish_wire_input")
    return {"schema": _SCHEMA, "installation_sha256": installation, "expected": asdict(expected)}


def _response(installation, expected):
    return {"schema": _SCHEMA, "request_sha256": digest(_request(installation, expected)),
            "native_invocation": expected.selected.invocation, "verified": True}


def _identity(value):
    require(type(value) is dict and set(value) == {"pid", "invocation"},
            "restarted_publish_wire_identity")
    return ControlProcessIdentity(**value)


def _parse(raw, installation):
    value = decode(raw, limit=_LIMIT)
    require(type(value) is dict and set(value) == {"schema", "installation_sha256", "expected"}
            and (value["schema"], value["installation_sha256"]) == (_SCHEMA, installation),
            "restarted_publish_wire_request")
    data = value["expected"]
    require(type(data) is dict and set(data) == set(ExpectedRestart.__dataclass_fields__),
            "restarted_publish_wire_request")
    expected = ExpectedRestart(**{**data, "previous": _identity(data["previous"]),
                                  "selected": _identity(data["selected"])})
    require(raw == wire(_request(installation, expected)), "restarted_publish_wire_request")
    return expected


def bind_restarted_publish_ingress(*, installation_sha256, native_uid, installer_uid,
                                   observe_native, observe_installer, read_verified, timeout=5):
    """Use only enrolled process identities; the caller cannot choose paths or effects."""
    installation = pinned_sha(installation_sha256)
    require(type(native_uid) is int and native_uid > 0 and type(installer_uid) is int
            and installer_uid >= 0 and installer_uid != native_uid
            and type(timeout) is int and 1 <= timeout <= 5
            and all(callable(p) for p in (observe_native, observe_installer, read_verified)),
            "restarted_publish_wire_binding")

    def serve(connection):
        with connection:
            require(os.geteuid() == native_uid and connection.family == socket.AF_UNIX
                    and connection.type == socket.SOCK_STREAM, "restarted_publish_wire_role")
            native, installer = observe_native(), observe_installer()
            require(type(native) is type(installer) is ControlProcessIdentity
                    and native.pid == os.getpid() and native.pid != installer.pid,
                    "restarted_publish_wire_owner")
            _peer_equals(connection, installer_uid, installer.pid)
            expected = _parse(_read_deadline(connection, timeout, limit=_LIMIT), installation)
            require(expected.selected == native, "restarted_publish_wire_selected")
            claim = read_verified(expected)
            require(type(claim) is NativeClaim and claim.attempt_id == expected.publish_attempt_id
                    and observe_native() == native and observe_installer() == installer,
                    "restarted_publish_wire_unverified")
            connection.settimeout(timeout)
            connection.sendall(wire(_response(installation, expected)))

    return serve


def bind_restarted_publish_client(*, installation_sha256, endpoint, installer_uid,
                                  observe_native, observe_installer, timeout=5):
    installation = pinned_sha(installation_sha256)
    require(type(endpoint) is OwnerEndpoint and type(installer_uid) is int and installer_uid >= 0
            and endpoint.uid != installer_uid and type(timeout) is int and 1 <= timeout <= 5
            and callable(observe_native) and callable(observe_installer), "restarted_publish_wire_binding")

    def verify(expected):
        selected, installer = observe_native(), observe_installer()
        require(type(expected) is ExpectedRestart
                and os.geteuid() == installer_uid and type(installer) is ControlProcessIdentity
                and installer.pid == os.getpid() and selected == expected.selected,
                "restarted_publish_wire_owner")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(timeout)
            connection.connect(str(endpoint.path))
            _peer_equals(connection, endpoint.uid, selected.pid)
            connection.sendall(wire(_request(installation, expected)))
            connection.shutdown(socket.SHUT_WR)
            raw = _read_deadline(connection, timeout, limit=_LIMIT)
        require(raw == wire(_response(installation, expected)) and observe_native() == selected
                and observe_installer() == installer, "restarted_publish_wire_unverified")
        return True

    return verify
