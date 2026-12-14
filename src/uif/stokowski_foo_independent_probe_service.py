"""Enrolled probe lookup and separately authenticated installer publication."""
from contextvars import ContextVar
from dataclasses import asdict, dataclass
import os
from pathlib import Path
import re
import socket
from subprocess import SubprocessError
import sys
from typing import Callable

from .effect_authority import pinned_sha
from .handoff_store import Hold, decode, digest, require, wire
from .service_identity_readback import IdentityReadbackExpectation
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _peer_equals, _read_deadline
from .stokowski_cloudflare.ordinary_provisioning import _protected_directory, _read_record_at
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity, bind_control_systemd_identity
from .stokowski_foo_deployment_owner_originals import bind_foo_deployment_owner_originals
from .stokowski_foo_independent_health import bind_foo_independent_health
from .stokowski_foo_independent_probe import (
    PreparedProbeOriginal, bind_foo_no_effect_probe_original, bind_foo_probe_retained_confirmation,
)
from .stokowski_foo_independent_probe_owner import (
    ProbeOriginalLocator, _exact_output, _separate_roots,
    bind_foo_protected_probe_owner, bind_protected_probe_original_reader,
)
from .stokowski_foo_normal_git_custody_ingress import _socket_custody
from .stokowski_foo_production_readbacks import FooSelectedDestination, bind_foo_live_destination_observer

_ACTIVE = ContextVar("authenticated_probe_locator", default=None)
_LIMIT = 4096
_TRIGGER = "uif.foo-independent-probe-publish/1"
_TRIGGER_FIELDS = {"trigger_enrollment_path", "trigger_enrollment_sha256"}


@dataclass(frozen=True)
class ProbeServiceCallbacks:
    """Supplied by the trusted installed launcher, not imported from a profile."""
    enrollment_sha256: str
    expected_status: IdentityReadbackExpectation
    observe_status: Callable
    observe_installed_source: Callable
    observe_listener: Callable
    observe_effect_trace: Callable
    observe_canonical: Callable
    observe_current_claim: Callable
    held_read: Callable | None = None
    writer_barrier: object | None = None
    # v3 enrolls a bootstrap reader independently of the delivery installer.
    # Store its unit, not an arbitrary identity callback, so dispatch binds and
    # rechecks the manager identity for each held request itself.
    held_reader_unit: str | None = None


@dataclass(frozen=True)
class ProbeOwnerService:
    endpoint: OwnerEndpoint
    peer_gid: int
    publish_protected_original: Callable
    lookup: Callable
    dispatch: Callable
    process_listener: bool


def _path(value):
    require(type(value) is str, "foo_probe_service_path")
    path = Path(value)
    require(path.is_absolute() and path != Path("/") and str(path) == value
            and ".." not in path.parts, "foo_probe_service_path")
    return path


def _trigger_enrollment(profile):
    present = set(profile) & _TRIGGER_FIELDS
    if not present:
        return None
    require(present == _TRIGGER_FIELDS, "foo_probe_trigger_profile")
    path = _path(profile["trigger_enrollment_path"])
    row = protected_record(path)
    require(type(row) is dict and set(row) == {"schema", "installer_unit", "installer_uid",
            "owner_unit", "socket", "probe_enrollment_sha256"}
            and row["schema"] == "uif.foo-probe-trigger-enrollment/1"
            and digest(row) == pinned_sha(profile["trigger_enrollment_sha256"])
            and type(row["installer_uid"]) is int and row["installer_uid"] == 0
            and type(row["installer_unit"]) is str
            and row["installer_unit"] not in (profile["owner_unit"], profile["peer_unit"],
                                              profile["destination"]["unit"])
            and (row["owner_unit"], row["socket"], row["probe_enrollment_sha256"]) ==
                (profile["owner_unit"], profile["socket"], profile["probe_enrollment_sha256"]),
            "foo_probe_trigger_enrollment")
    return row


def _probe_request(raw, schema):
    message = decode(raw, limit=_LIMIT)
    require(type(message) is dict and set(message) == {"schema", "operation", "continuation_sha256"}
            and message["schema"] == schema and raw == wire(message), "foo_probe_service_request")
    return message, ProbeOriginalLocator(message["operation"], message["continuation_sha256"])


def bind_foo_probe_publish_client(*, profile_path, profile_sha256, timeout=5):
    """Installer launcher pins protected site/enrollment; one call, never retries."""
    profile_path = _path(str(profile_path))
    profile = protected_record(profile_path)
    require(type(profile) is dict and digest(profile) == pinned_sha(profile_sha256)
            and profile.get("schema") == "uif.foo-independent-probe-site/1"
            and type(timeout) is int and 1 <= timeout <= 5, "foo_probe_trigger_profile")
    trigger = _trigger_enrollment(profile)
    require(trigger is not None, "foo_probe_trigger_disabled")
    endpoint = OwnerEndpoint(_path(profile["socket"]), 0)
    probe = bind_control_systemd_identity(profile["owner_unit"])
    installer = bind_control_systemd_identity(trigger["installer_unit"])

    def publish(locator):
        require(type(locator) is ProbeOriginalLocator, "foo_probe_owner_locator")
        selected, caller = probe(), installer()
        require(type(selected) is type(caller) is ControlProcessIdentity
                and os.getresuid() == (0, 0, 0) and caller.pid == os.getpid()
                and selected.pid != caller.pid and protected_record(profile_path) == profile
                and _trigger_enrollment(profile) == trigger, "foo_probe_trigger_owner")
        message = {"schema": _TRIGGER, **asdict(locator)}
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(timeout)
            _socket_custody(endpoint, profile["peer_gid"])
            connection.connect(str(endpoint.path))
            _peer_equals(connection, 0, selected.pid)
            connection.sendall(wire(message))
            connection.shutdown(socket.SHUT_WR)
            raw = _read_deadline(connection, timeout, limit=_LIMIT)
        result = decode(raw, limit=_LIMIT)
        require(type(result) is dict and set(result) == {"schema", "request_sha256",
                "owner_invocation", "probe_sha256", "health_sha256"}
                and raw == wire(result) and result["schema"] == _TRIGGER
                and result["request_sha256"] == digest(message)
                and result["owner_invocation"] == selected.invocation
                and probe() == selected and installer() == caller
                and protected_record(profile_path) == profile and _trigger_enrollment(profile) == trigger,
                "foo_probe_trigger_response")
        return {key: pinned_sha(result[key]) for key in ("probe_sha256", "health_sha256")}

    return publish


def bind_foo_probe_service(*, profile_path, profile_sha256, callbacks, check_only=False):
    """Validate a protected profile; check-only opens neither socket nor originals."""
    require(isinstance(profile_path, Path) and type(callbacks) is ProbeServiceCallbacks
            and type(check_only) is bool, "foo_probe_service_binding")
    _path(str(profile_path))
    row = protected_record(profile_path)
    require(type(row) is dict and set(row) - {"effect_stream"} - _TRIGGER_FIELDS == {"schema", "callback_enrollment_sha256",
            "probe_enrollment_sha256", "publisher_enrollment_sha256", "install_enrollment_sha256",
            "owner_unit", "peer_unit", "peer_uid", "peer_gid", "socket", "destination",
            "input_root", "journal_root", "receipt_root", "health_root", "install_root", "listeners"}
            and row["schema"] == "uif.foo-independent-probe-site/1"
            and digest(row) == pinned_sha(profile_sha256), "foo_probe_service_profile")
    keys = ("callback_enrollment_sha256", "probe_enrollment_sha256",
            "publisher_enrollment_sha256", "install_enrollment_sha256")
    require(len({pinned_sha(row[k]) for k in keys}) == len(keys)
            and row[keys[0]] == pinned_sha(callbacks.enrollment_sha256)
            and all(callable(getattr(callbacks, k)) for k in ("observe_status",
                "observe_installed_source", "observe_listener", "observe_effect_trace",
                "observe_canonical", "observe_current_claim")), "foo_probe_service_callbacks")
    require((callbacks.held_read is None) == (callbacks.held_reader_unit is None)
            and (callbacks.held_read is None or callable(callbacks.held_read))
            and (callbacks.held_reader_unit is None or
                 (type(callbacks.held_reader_unit) is str
                  and callbacks.held_reader_unit.endswith('.service'))), "foo_probe_service_callbacks")
    require(all(type(row[k]) is int and 0 < row[k] < 2**32-1 for k in ("peer_uid", "peer_gid"))
            and row["peer_unit"] != row["owner_unit"], "foo_probe_service_peer")
    trigger = _trigger_enrollment(row)
    endpoint = OwnerEndpoint(_path(row["socket"]), 0)
    live_owner = bind_control_systemd_identity(row["owner_unit"])
    live_peer = bind_control_systemd_identity(row["peer_unit"])
    roots = {k: _path(row[k]) for k in ("input_root", "journal_root", "receipt_root",
                                       "health_root", "install_root")}
    _separate_roots(*roots.values(), endpoint.path, profile_path)
    raw_destination = row["destination"]
    require(type(raw_destination) is dict and set(raw_destination) ==
            {"repository", "unit", "selection_path", "receipt_root", "entry_path"}
            and raw_destination["unit"] != row["owner_unit"], "foo_probe_service_destination")
    destination = FooSelectedDestination(**{k: _path(v) if k.endswith(("_path", "_root")) else v
                                           for k,v in raw_destination.items()})
    _separate_roots(*roots.values(), destination.receipt_root)
    live = bind_foo_live_destination_observer(destination)
    require(type(row["listeners"]) is list and all(type(x) is list and len(x) == 2
                                                      for x in row["listeners"]),
            "foo_probe_service_listener_profile")
    health = bind_foo_independent_health(destination=destination, expected_status=callbacks.expected_status,
        listener_enrollments=tuple(tuple(x) for x in row["listeners"]),
        observe_status=callbacks.observe_status, observe_live=live,
        observe_installed_source=callbacks.observe_installed_source,
        observe_listener=callbacks.observe_listener, observe_effect_trace=callbacks.observe_effect_trace)
    if check_only:
        return None
    def owner():
        selected = live_owner()
        require(os.getresuid() == (0, 0, 0) and type(selected) is ControlProcessIdentity
                and selected.pid == os.getpid() and protected_record(profile_path) == row,
                "foo_probe_service_current_owner")
        return selected

    owner()
    if "effect_stream" in row:
        from .stokowski_foo_effect_feed import start_enrolled_reporting
        start_enrolled_reporting(row["effect_stream"], "probe", row["owner_unit"])
    enrollment = row["probe_enrollment_sha256"]
    installer = row["install_enrollment_sha256"]
    publisher = row["publisher_enrollment_sha256"]
    read_install, _ = bind_foo_deployment_owner_originals(install_root=roots["install_root"],
        probe_root=roots["receipt_root"], install_enrollment_sha256=installer, probe_enrollment_sha256=enrollment)
    dependencies = dict(destination=destination, install_enrollment_sha256=installer,
        probe_enrollment_sha256=enrollment, observe_install=read_install, observe_live=live,
        observe_installed_source=callbacks.observe_installed_source, observe_canonical=callbacks.observe_canonical)
    prepare = bind_foo_no_effect_probe_original(**dependencies, observe_probe_owner=owner, observe_health=health)
    publish = bind_foo_protected_probe_owner(owner_unit=row["owner_unit"],
        probe_enrollment_sha256=enrollment, publisher_enrollment_sha256=publisher, prepare=prepare,
        confirm_retained_current=bind_foo_probe_retained_confirmation(**dependencies),
        observe_current_claim=callbacks.observe_current_claim,
        **{k:v for k,v in roots.items() if k != "install_root"})
    read_source = bind_protected_probe_original_reader(input_root=roots["input_root"],
                                                       publisher_enrollment_sha256=publisher)
    def retained(locator):
        proof = read_source(locator)
        with _protected_directory(roots["journal_root"], 0) as fd:
            raw = _read_record_at(fd, "pending-" + locator.operation + ".json", 0)
        require(raw is not None, "foo_probe_service_original_missing")
        saved = decode(raw, limit=65536)
        require(type(saved) is dict and set(saved) == {"schema", "locator", "leaf",
                "probe_original", "health_original"}
                and saved["schema"] == "uif.foo-independent-probe-pending/1"
                and saved["locator"] == asdict(locator) and wire(saved) == raw, "foo_probe_service_original")
        output = PreparedProbeOriginal(saved["leaf"], wire(saved["probe_original"]), wire(saved["health_original"]))
        _, receipt, _ = _exact_output(locator, proof, output, enrollment)
        with _protected_directory(roots["receipt_root"], 0) as fd:
            require(_read_record_at(fd, output.leaf, 0) == output.raw, "foo_probe_service_receipt_missing")
        health_leaf = "health-" + receipt["probe"]["receipt_sha256"] + ".json"
        with _protected_directory(roots["health_root"], 0) as fd:
            require(_read_record_at(fd, health_leaf, 0) == output.health_original, "foo_probe_service_health_missing")
        require(read_source(locator) == proof, "foo_probe_service_lookup_changed")
        return digest(receipt), digest(decode(output.health_original, limit=16384))

    def lookup(connection, request):
        selected, peer = owner(), live_peer()
        require(type(peer) is ControlProcessIdentity and peer.pid != selected.pid, "foo_probe_service_peer")
        _peer_equals(connection, row["peer_uid"], peer.pid)
        message, locator = _probe_request(request, "uif.foo-independent-probe-lookup/1")
        probe_sha, _ = retained(locator)
        require(owner() == selected and live_peer() == peer, "foo_probe_service_lookup_changed")
        return wire({"schema": message["schema"], "request_sha256": digest(message),
                     "owner_invocation": selected.invocation, "probe_sha256": probe_sha})

    def publish_protected_original(locator):
        owner()
        require(_ACTIVE.get() is None, "foo_probe_service_busy")
        token = _ACTIVE.set(locator)
        try:
            if callbacks.writer_barrier is None:
                return publish(locator)
            from .stokowski_foo_writer_barrier import guard_send
            from .stokowski_foo_writer_barrier import DeferredSuccessor, WriterBarrier
            require(type(callbacks.writer_barrier) in (WriterBarrier, DeferredSuccessor),
                    'foo_probe_service_writer_barrier')
            if type(callbacks.writer_barrier) is DeferredSuccessor:
                with callbacks.writer_barrier.sending():
                    return publish(locator)
            with guard_send(callbacks.writer_barrier):
                return publish(locator)
        finally:
            _ACTIVE.reset(token)

    live_installer = bind_control_systemd_identity(trigger["installer_unit"]) if trigger else None
    held_reader = (bind_control_systemd_identity(callbacks.held_reader_unit)
                   if callbacks.held_reader_unit is not None else None)

    def held_refusal(error):
        """Emit a bounded diagnostic without disclosing a request or response."""
        kind = ({Hold: 'Hold', OSError: 'OSError', SubprocessError: 'SubprocessError',
                 TimeoutError: 'TimeoutError', ValueError: 'ValueError'}.get(type(error), 'Exception'))
        code = 'none'
        if type(error) is Hold and re.fullmatch(r'[a-z0-9_]{1,96}', str(error)):
            code = str(error)
        print('foo_probe_held_read_refused type=' + kind + ' code=' + code,
              file=sys.stderr, flush=True)

    def dispatch(connection, request):
        message = decode(request, limit=_LIMIT)
        if type(message) is dict and message.get("schema") == "uif.foo-independent-probe-lookup/1":
            return lookup(connection, request)
        require(trigger is not None, "foo_probe_trigger_disabled")
        if type(message) is dict and message.get("schema") == "uif.foo-held-probe-read/1":
            try:
                selected = owner()
                # Preserve the legacy peer refusal order where a profile has
                # no held-reader enrollment at all.  A real held callback,
                # however, can only proceed with the explicit reader unit.
                reader_identity = held_reader if held_reader is not None else live_installer
                reader_peer = reader_identity()
                require(type(reader_peer) is ControlProcessIdentity and reader_peer.pid != selected.pid
                        and connection.family == socket.AF_UNIX and connection.type == socket.SOCK_STREAM,
                        "foo_probe_held_read_peer")
                _peer_equals(connection, 0, reader_peer.pid)
                require(_trigger_enrollment(row) == trigger and callable(callbacks.held_read)
                        and held_reader is not None and owner() == selected,
                        "foo_probe_held_read_enrollment")
                result = callbacks.held_read(connection, request)
                require(type(result) is bytes and 0 < len(result) <= 65536
                        and connection.family == socket.AF_UNIX and connection.type == socket.SOCK_STREAM
                        and owner() == selected and held_reader() == reader_peer
                        and _trigger_enrollment(row) == trigger,
                        "foo_probe_held_read_changed")
                return result
            except Exception as error:
                held_refusal(error)
                raise
        selected, installer_peer = owner(), live_installer()
        require(type(installer_peer) is ControlProcessIdentity and installer_peer.pid != selected.pid
                and connection.family == socket.AF_UNIX and connection.type == socket.SOCK_STREAM,
                "foo_probe_trigger_peer")
        _peer_equals(connection, 0, installer_peer.pid)
        message, locator = _probe_request(request, _TRIGGER)
        require(_trigger_enrollment(row) == trigger and live_installer() == installer_peer
                and owner() == selected, "foo_probe_trigger_enrollment_changed")
        # No transport retry: pending originals are reconciled by the existing publisher.
        result = publish_protected_original(locator)
        probe_sha, health_sha = retained(locator)
        require(result["probe_sha256"] == probe_sha and owner() == selected
                and live_installer() == installer_peer and _trigger_enrollment(row) == trigger,
                "foo_probe_trigger_changed")
        return wire({"schema": _TRIGGER, "request_sha256": digest(message),
                     "owner_invocation": selected.invocation, "probe_sha256": probe_sha,
                     "health_sha256": health_sha})

    return ProbeOwnerService(endpoint, row["peer_gid"], publish_protected_original, lookup, dispatch, trigger is not None)


def run_foo_probe_owner_entry(*, profile_path, profile_sha256, callbacks, check_only=False):
    """Installed host launcher supplies callbacks; activation dispatches lookup and enrolled installer requests."""
    service = bind_foo_probe_service(profile_path=profile_path, profile_sha256=profile_sha256,
                                     callbacks=callbacks, check_only=check_only)
    if check_only:
        return
    if service.process_listener:
        from .stokowski_foo_process_listener import owner_listener
        listener = owner_listener(service.endpoint, service.peer_gid)
    else:
        require(os.environ.get("LISTEN_PID") == str(os.getpid()) and os.environ.get("LISTEN_FDS") == "1",
                "foo_probe_service_activation")
        listener = socket.socket(fileno=3)
    with listener as server:
        _socket_custody(service.endpoint, service.peer_gid)
        require(server.family == socket.AF_UNIX and server.type == socket.SOCK_STREAM
                and server.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
                and server.getsockname() == str(service.endpoint.path), "foo_probe_service_socket")
        while True:
            connection, _ = server.accept()
            with connection:
                try:
                    result = service.dispatch(connection, _read_deadline(connection, 5, limit=_LIMIT))
                    connection.settimeout(5)
                    connection.sendall(result)
                except (Hold, OSError, SubprocessError):
                    pass


def bind_foo_probe_observation_callbacks(*, enrollment_path, enrollment_sha256, destination,
        expected_status, observe_status, observe_listener, observe_canonical, observe_current_claim):
    """Installed launcher wiring for the existing probe service callbacks.

    The protected enrollment is independently pinned by the launcher, and its
    digest is the site's callback enrollment. Native status/listener and
    canonical/claim readers retain their existing owner enrollments. This binds
    concrete source and accounting readers without activating a service.
    """
    from .stokowski_foo_independent_observers import (
        bind_foo_accounted_read_trace, bind_foo_installed_source_observer,
    )
    enrollment_path = _path(str(enrollment_path))
    pin = pinned_sha(enrollment_sha256)
    row = protected_record(enrollment_path)
    require(type(row) is dict and set(row) == {'schema', 'source_path', 'source_sha256',
            'accounting_path', 'accounting_sha256'}
            and row['schema'] == 'uif.foo-probe-observation-enrollment/1'
            and digest(row) == pin
            and len({pin, pinned_sha(row['source_sha256']), pinned_sha(row['accounting_sha256'])}) == 3
            and all(callable(x) for x in (observe_status, observe_listener, observe_canonical,
                                         observe_current_claim)), 'foo_probe_observation_enrollment')
    source_path, accounting_path = _path(row['source_path']), _path(row['accounting_path'])
    require(len({enrollment_path, source_path, accounting_path, destination.selection_path}) == 4,
            'foo_probe_observation_separation')
    return ProbeServiceCallbacks(pin, expected_status, observe_status,
        bind_foo_installed_source_observer(destination=destination, source_path=source_path,
                                           source_sha256=row['source_sha256']),
        observe_listener, bind_foo_accounted_read_trace(enrollment_path=accounting_path,
            enrollment_sha256=row['accounting_sha256'], destination=destination),
        observe_canonical, observe_current_claim)
