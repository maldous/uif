"""Mount normal Foo publication and continuation beside Native completion."""
from dataclasses import replace
import os
import socket
import struct

from .handoff_store import decode, require, wire
from .stokowski_cloudflare.ordinary_admission_evidence import ApprovedOrdinaryAdmission
from .stokowski_cloudflare import ordinary_control_approved_plan_transport as approved_plan
from .stokowski_control_writable_provision import ReviewedWritableControlPlan
from .stokowski_cloudflare.ordinary_control_launch import ControlLaunchBinding
from .stokowski_cloudflare.ordinary_foo_control_site import FooControlMaterial
from .stokowski_cloudflare.ordinary_owner_transport import _ADMISSION, _COMPLETION, _hint, _read_deadline
from .stokowski_foo_admission_publication_transport import SCHEMA as PUBLICATION_SCHEMA
from .stokowski_foo_normal_owner_package import FooControlIntakePorts, bind_foo_normal_control_publisher_ingress
from .stokowski_foo_retirement_fence import shared_retirement_fence
from .stokowski_normal_delivery_transport import SCHEMA as CONTINUATION_SCHEMA, bind_control_normal_delivery_ingress

from .stokowski_foo_normal_terminal_transport import (
    SCHEMA as TERMINAL_SCHEMA, PUBLICATION_ATTEST_SCHEMA, bind_foo_normal_terminal_ingress,
)

_LIMIT = 65536


class _ReadOnceConnection:
    """Replay one bounded request while retaining the real kernel peer and reply socket."""
    def __init__(self, connection, raw):
        self._connection = connection
        self._raw = raw

    def __getattr__(self, name):
        return getattr(self._connection, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False  # The outer listener owns the socket lifetime.

    def recv(self, size):
        result, self._raw = self._raw[:size], self._raw[size:]
        return result


def mount_foo_normal_control_completion(*, binding, material, site, control, timeout=10, attest_terminal=None, publication_only=False):
    """Return the selected Control binding with exact, separate owner routes."""
    require(type(binding) is ControlLaunchBinding and type(material) is FooControlMaterial
            and type(control) is FooControlIntakePorts and callable(binding.completion_ingress)
            and type(timeout) is int and 1 <= timeout <= 60
            and (binding.control_uid, binding.native_uid, binding.release_binding_sha256,
                 binding.installation_sha256, binding.control_identity)
            == (material.control_uid, material.native_uid, material.release_binding_sha256,
                material.installation_sha256, material.control_identity),
            "foo_normal_completion_binding")
    publication = bind_foo_normal_control_publisher_ingress(site=site, control=control, material=material)

    def advance(hint):
        return control.advance(hint)

    advance.read_original = control.read_continuation
    continuation = bind_control_normal_delivery_ingress(control_uid=material.control_uid,
        native_uid=material.native_uid, release_sha256=material.release_binding_sha256,
        advance=advance, timeout=timeout)

    terminal = (bind_foo_normal_terminal_ingress(native_uid=material.native_uid,
                    control_uid=material.control_uid, release_sha256=material.release_binding_sha256,
                    attest=attest_terminal, publication_only=publication_only) if attest_terminal is not None else None)

    def serve(connection):
        with connection:
            require(os.geteuid() == material.control_uid and connection.family == socket.AF_UNIX
                    and connection.type == socket.SOCK_STREAM, "foo_normal_completion_role")
            _, uid, _ = struct.unpack("iII", connection.getsockopt(
                socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("iII")))
            require(uid in (0, material.native_uid), "foo_normal_completion_peer")
            raw = _read_deadline(connection, timeout, limit=_LIMIT)
            packet = decode(raw, limit=_LIMIT)
            require(type(packet) is dict, "foo_normal_completion_request")
            schema = packet.get("schema")
            if uid == 0:
                require(schema == PUBLICATION_SCHEMA, "foo_normal_completion_publisher_scope")
                with shared_retirement_fence():
                    return publication(_ReadOnceConnection(connection, raw))
            require(schema != PUBLICATION_SCHEMA, "foo_normal_completion_native_scope")
            if schema == CONTINUATION_SCHEMA:
                with shared_retirement_fence():
                    return continuation(_ReadOnceConnection(connection, raw))
            if terminal is not None and schema == (PUBLICATION_ATTEST_SCHEMA if publication_only else TERMINAL_SCHEMA):
                with shared_retirement_fence():
                    return terminal(connection, raw, packet)
            require(schema not in (PUBLICATION_ATTEST_SCHEMA, TERMINAL_SCHEMA),
                    "foo_normal_completion_unselected_attestation")
            if schema == approved_plan._SCHEMA:
                release = material.release_binding_sha256
                require(set(packet) == {'schema', 'release_sha256', 'hint'}
                        and packet['release_sha256'] == release,
                        'foo_normal_approved_plan_request')
                hint = _hint(wire(packet['hint']), _ADMISSION, release)
                require(raw == approved_plan._request(release, hint), 'foo_normal_approved_plan_request')
                if hint.project == 'UIF':
                    with shared_retirement_fence():
                        plan = site['read_writable_plan'](hint)
                        if plan is None:
                            return binding.completion_ingress(_ReadOnceConnection(connection, raw))
                        require(type(plan) is ReviewedWritableControlPlan,
                                'foo_normal_approved_plan_type')
                        checkout = plan.checkout
                        require((checkout.plan.project, checkout.plan.attempt.scope.key.issue_id,
                                 checkout.plan.attempt.scope_sha256)
                                == (hint.project, hint.issue_id, hint.scope_sha256),
                                'foo_normal_approved_plan_scope')
                        result = ApprovedOrdinaryAdmission(checkout.plan, plan.grant,
                            material.workspace_roots['UIF'], checkout.approved_workspace_sha256,
                            material.installation_sha256)
                        require(approved_plan._plan(approved_plan._entry(result)) == result,
                                'foo_normal_approved_plan_entry')
                        connection.sendall(approved_plan._reply(raw, result))
                        return
            if packet.get('kind') == _COMPLETION and _hint(
                    raw, _COMPLETION, material.release_binding_sha256).project == 'UIF':
                with shared_retirement_fence():
                    return binding.completion_ingress(_ReadOnceConnection(connection, raw))
            return binding.completion_ingress(_ReadOnceConnection(connection, raw))

    return replace(binding, completion_ingress=serve)
