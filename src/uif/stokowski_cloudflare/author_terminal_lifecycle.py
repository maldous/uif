"""Mount the Author-only exchange in the enrolled Foo Native and Control roles."""
from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import socket
import subprocess
from threading import Thread

from ..handoff_store import Hold, require
from ..native_model_adapter import Unavailable
from ..stokowski_foo_retirement_fence import shared_retirement_fence
from ..stokowski_writable_author_runtime import WritableAuthorRuntime
from .assess_observer_lifecycle import _serve
from .author_terminal_transport import (
    bind_control_author_settlement_ingress, bind_foo_author_control,
    bind_native_author_completion_reader, bind_native_author_observation_client,
    bind_native_author_observation_ingress, bind_native_author_original,
)
from .ordinary_owner_transport import OwnerEndpoint
from .ordinary_role_listener import open_enrolled_listener
from .remote_authority import UnixAuthorityTransport

_RUN = Path("/run/uif-1348-7cf1f8ae")
NATIVE_AUTHOR_ROOT = _RUN / "native/author-original-root.sock"
NATIVE_AUTHOR_CONTROL = _RUN / "native/author-original-control.sock"
CONTROL_AUTHOR_SETTLEMENT = _RUN / "control/author-settlement.sock"
_AUTHORITY_CONTROL = Path("/run/uif-local-authority-candidate/control.sock")


def _unit_pid(unit):
    try:
        result = subprocess.check_output(
            ("/usr/bin/systemctl", "show", "-p", "MainPID", "--value", unit),
            stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={"LC_ALL": "C"},
            timeout=3, text=True)
        pid = int(result.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        raise Hold("foo_author_enrolled_pid_unavailable") from None
    require(pid > 0, "foo_author_enrolled_pid_unavailable")
    return pid


def _native_pid():
    return _unit_pid("stokowski-foo.service")


def _control_pid():
    return _unit_pid("uif1348-control.service")


def _authority_pid():
    return _unit_pid("uif-local-authority-candidate.service")


@contextmanager
def _serve_control_observer(handler):
    """Apply only the enrolled Control-account ACL; PID validation is at ingress."""
    with open_enrolled_listener(endpoint=OwnerEndpoint(NATIVE_AUTHOR_CONTROL, 1000),
                                group_id=os.getegid(), approved_peer_uid=983) as listener:
        import selectors
        signal, stop = socket.socketpair()
        with signal, stop, selectors.DefaultSelector() as selector:
            selector.register(signal, selectors.EVENT_READ)
            selector.register(listener, selectors.EVENT_READ)

            def serve():
                while True:
                    ready = selector.select()
                    if any(key.fileobj is signal for key, _ in ready):
                        return
                    with listener.accept()[0] as conn:
                        try:
                            handler(conn)
                        except (Unavailable, Hold, OSError, KeyError, TypeError, ValueError):
                            continue

            thread = Thread(target=serve, daemon=True, name="native-author-control-observer")
            thread.start()
            try:
                yield
            finally:
                stop.sendall(b"x")
                thread.join(6)


@contextmanager
def mount_foo_native_author_observers(*, composition, owner, author_runtime, resolve_terminal_route,
                                     release_sha256):
    """Mount separate Control/root read-only listeners under the live Native owner."""
    require(os.getpid() == _native_pid() and os.getuid() == os.geteuid() == 1000
            and owner.project_name == "UIF" and type(author_runtime) is WritableAuthorRuntime,
            "foo_author_native_owner")
    observe = bind_native_author_original(
        remote=composition.remote, resolve_author_admission=author_runtime.resolve_author_admission,
        resolve_terminal_route=resolve_terminal_route,
        observe_no_start_baseline=author_runtime.observe_no_start_baseline)
    control = bind_native_author_observation_ingress(endpoint=NATIVE_AUTHOR_CONTROL, caller_uid=983,
        caller_pid=_control_pid, release_sha256=release_sha256, observe=observe)
    root = bind_native_author_observation_ingress(endpoint=NATIVE_AUTHOR_ROOT, caller_uid=0,
        caller_pid=_authority_pid, release_sha256=release_sha256, observe=observe)
    # Both sockets must be mounted before admissions can execute. Failed second
    # bind unwinds the first and never leaves a one-sided owner ready.
    with ExitStack() as stack:
        stack.enter_context(_serve_control_observer(control))
        stack.enter_context(_serve(NATIVE_AUTHOR_ROOT, root, 0o600))
        yield


def bind_foo_native_author_completion_reader(*, release_sha256):
    return bind_native_author_completion_reader(endpoint=CONTROL_AUTHOR_SETTLEMENT,
        control_pid=_control_pid, release_sha256=release_sha256)


def build_foo_author_settlement_lane(*, material, transport):
    """Called only by the separately pinned Control assembly/SO_PEERCRED lane."""
    require(os.getpid() == _control_pid() and os.getuid() == os.geteuid() == material.control_uid == 983
            and material.native_uid == 1000 and type(transport) is UnixAuthorityTransport
            and type(material.local_authority_endpoint) is OwnerEndpoint
            and material.local_authority_endpoint.path == _AUTHORITY_CONTROL
            and material.local_authority_endpoint.uid == material.local_authority_directory_uid == 0,
            "foo_author_control_owner")
    observe = bind_native_author_observation_client(endpoint=NATIVE_AUTHOR_CONTROL, caller_uid=983,
        native_pid=_native_pid, release_sha256=material.release_binding_sha256)
    process = bind_foo_author_control(journal=material.completion_root, identity=material.control_identity,
        installation_sha256=material.installation_sha256, transport=transport, observe_terminal=observe)

    def settle(attempt_id, original_sha256):
        with shared_retirement_fence():
            return process(attempt_id, original_sha256)

    return bind_control_author_settlement_ingress(endpoint=CONTROL_AUTHOR_SETTLEMENT, native_pid=_native_pid,
        process=settle, release_sha256=material.release_binding_sha256)
