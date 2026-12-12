"""Project-specific normal writable admission through the existing Native inlet."""
from contextlib import ExitStack
from dataclasses import replace
import os
import socket

from .handoff_store import Hold, decode, require
from .stokowski_cloudflare.ordinary_control_launch import ControlLaunchBinding
from .stokowski_cloudflare.ordinary_owner_transport import (
    _ACK, _ADMISSION, _ADMISSION_BATCH, _ASSESS_ADMISSION, _admission_batch, _batch_hints, _hint,
    _peer_equals, _read_deadline,
)
from .stokowski_foo_normal_control_completion import _ReadOnceConnection
from .stokowski_foo_normal_owner_package import FooControlIntakePorts
from .stokowski_foo_retirement_fence import shared_retirement_fence


def mount_foo_normal_control_admission(*, binding, control, notify_publisher, timeout=50):
    """Attach writable Control intake without replacing other admission modes.

    A publisher notification contains only a locator for an already prepared
    admission. The existing publisher still authenticates Control and Native
    placement on its own; neither the notification nor the ACK is admission.
    """
    require(type(binding) is ControlLaunchBinding and "UIF" in binding.projects
            and type(control) is FooControlIntakePorts and callable(notify_publisher)
            and type(timeout) is int and 1 <= timeout <= 60,
            "foo_normal_control_admission_binding")
    release = binding.release_binding_sha256

    def mount(previous):
        require(callable(previous), "foo_normal_control_admission_previous")

        def receive(connection):
            with connection:
                require(os.geteuid() == binding.control_uid and connection.family == socket.AF_UNIX
                        and connection.type == socket.SOCK_STREAM, "foo_normal_control_admission_role")
                _peer_equals(connection, binding.native_uid)
                raw = _read_deadline(connection, timeout)
                packet = decode(raw)
                require(type(packet) is dict, "foo_normal_control_admission_request")
                if packet.get("kind") == _ADMISSION:
                    hint = _hint(raw, _ADMISSION, release)
                    if hint.project != "UIF":
                        return previous(_ReadOnceConnection(connection, raw))
                    with shared_retirement_fence():
                        control.prepare(hint)
                        notify_publisher(hint)
                elif packet.get("kind") == _ADMISSION_BATCH:
                    hints = _batch_hints(raw, packet, release)
                    selected = tuple(hint for hint in hints if hint.project == "UIF")
                    peers = tuple(hint for hint in hints if hint.project != "UIF")
                    if not selected:
                        return previous(_ReadOnceConnection(connection, raw))
                    pending = None
                    with ExitStack() as stack:
                        try:
                            stack.enter_context(shared_retirement_fence())
                        except (Hold, OSError):
                            if not peers:
                                raise
                        else:
                            prepared = control.prepare_batch(selected)
                            require(type(prepared) is tuple and len(prepared) == len(selected),
                                    "foo_normal_control_admission_result")
                            for hint, result in zip(selected, prepared, strict=True):
                                if result is not None:
                                    try:
                                        notify_publisher(hint)
                                    except (Hold, OSError) as error:
                                        pending = pending or error
                    if peers:
                        # The other projects still receive their ordinary
                        # notification. Its ACK never attests any UIF row.
                        return previous(_ReadOnceConnection(connection, _admission_batch(release, peers)))
                    if pending is not None:
                        raise pending  # Use the same original after an uncertain notification.
                elif packet.get("kind") == _ASSESS_ADMISSION:
                    _hint(raw, _ASSESS_ADMISSION, release)
                    with shared_retirement_fence():
                        return previous(_ReadOnceConnection(connection, raw))
                else:
                    return previous(_ReadOnceConnection(connection, raw))
                connection.sendall(_ACK)

        return receive

    return replace(binding, normal_admission_mount=mount)
