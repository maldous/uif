"""Read held Native originals via the existing Native and Probe sockets.

The commissioned owner supplies the protected enrollment and its local
exclusion verifier. Requests carry no paths, targets, projections or actions.
No request handler here creates an original or changes an admission decision.
"""
from dataclasses import asdict, dataclass, fields, replace
import errno
from hashlib import sha256
import os
from pathlib import Path
import secrets
import select
import socket
from time import monotonic

from .effect_authority import pinned_sha
from .handoff_store import Hold, decode, digest, require, wire
from .stokowski_cloudflare.ordinary_owner_transport import _read_deadline
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_cloudflare.retained_retry_holds import HeldRetry
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity
from .stokowski_foo_accounting_owner import _bind_identity_batch
from .stokowski_foo_held_activity import NativeHeldActivity, bind_foo_held_activity_readback
from .stokowski_foo_held_checkpoint import HeldNativeFailedCheckpoint
from .stokowski_foo_held_cutover import HeldReadback
from .stokowski_foo_held_loop import HeldNativeLoop, NativeResumeHandoff
from .stokowski_foo_isolated_hold import InertUnavailableHold, encode_inert_hold, parse_inert_original
from .stokowski_foo_writer_barrier import WriterBarrier
from .stokowski_foo_independent_observers import bind_foo_accounted_read_trace
from .stokowski_foo_install_notice import _peer
from .stokowski_foo_production_readbacks import FooSelectedDestination
from .stokowski_diagnostics import held_read_diagnostic, held_read_parent

_NATIVE = 'uif.foo-held-native-read/1'
_PROBE = 'uif.foo-held-probe-read/1'
_LIMIT = 65536
_IDLE_LIVENESS_SECONDS = 0.25
_PINS = ('installation_sha256', 'operation_sha256', 'release_sha256', 'selection_sha256',
         'continuation_sha256', 'deployment_sha256', 'accounting_sha256')


def _held_read_event(role, outcome, reason, started, *, raw=None, error=None):
    """Emit a redacted observation for an already-locally-known frame.

    ``raw`` is used solely after it is either our canonical outgoing request or
    an inbound frame that this endpoint has already authenticated and checked.
    The diagnostics helper hashes it; no request material is retained.
    """
    held_read_diagnostic(role, outcome, reason, started,
                         operation=sha256(raw).hexdigest() if type(raw) is bytes else None,
                         error=error)


def _read_reply(connection, *, limit, pending, observe=None):
    """Read one complete authenticated observation without an elapsed verdict.

    This path carries no command or acknowledgement that could authorize an
    effect. A quiet socket is only a liveness checkpoint: it revalidates the
    same enrolled peer and continues reading the same request. EOF, peer/owner
    drift, or a caller cancellation through ``pending`` are the only terminal
    outcomes here; quiet bytes never authorize a new request.
    """
    output = bytearray()
    try:
        while len(output) <= limit:
            connection.settimeout(_IDLE_LIVENESS_SECONDS)
            try:
                chunk = connection.recv(min(4096, limit + 1 - len(output)))
            except socket.timeout:
                if observe is not None:
                    observe('observed', 'reader_refresh', None)
                pending()
                continue
            if not chunk:
                if not output and observe is not None:
                    observe('eof', 'evidence_missing', None)
                require(output, 'foo_held_transport_unresolved')
                return bytes(output)
            output.extend(chunk)
    except Hold:
        raise
    except (OSError, TimeoutError) as exc:
        if observe is not None:
            observe('unavailable', 'reader_unavailable', exc)
        raise Hold('foo_held_transport_unresolved') from exc
    raise Hold('foo_held_transport_size')


def _connect_until_ready(connection, path, pending):
    """Complete one Unix connect while observing the existing owner state.

    On Linux AF_UNIX, EAGAIN means a full listener backlog and no connection
    has been initiated. It is therefore safe to yield, revalidate the current
    owner/cancellation state, and retry this same socket before any request is
    sent. Other errors are terminal; SO_ERROR is deliberately not used to
    reinterpret EAGAIN as an established peer.
    """
    try:
        pending()
        connection.setblocking(False)
        while True:
            try:
                result = connection.connect_ex(str(path))
            except BlockingIOError:
                result = errno.EAGAIN
            if result == 0:
                break
            require(result == errno.EAGAIN, 'foo_held_transport_unresolved')
            # This is a yield/revalidation cadence only. It is never a
            # timeout verdict, send retry, or authorization to change request.
            select.select((), (), (), _IDLE_LIVENESS_SECONDS)
            pending()
        connection.setblocking(True)
        pending()
    except Hold:
        raise
    except OSError as exc:
        raise Hold('foo_held_transport_unresolved') from exc


def _refresh_one_stale(observe):
    """Allow one request-bound new observation after a stale bracket.

    The rejected result was never returned, persisted, or used for an effect.
    A second failure remains unresolved; this deliberately is not a polling
    loop.
    """
    try:
        return observe()
    except Hold as exc:
        if exc.args != ('foo_held_activity_stale',):
            raise
    return observe()


def _path(name):
    require(type(name) is str and name.startswith('/') and not name.startswith('//')
            and name != '/' and '..' not in Path(name).parts and str(Path(name)) == name,
            'foo_held_transport_path')
    return Path(name)


class HeldReadBinding:
    """One protected operation and direction, independently loaded by each role."""

    def __init__(self, *, path, sha256, verify_exclusion):
        self.path, self.pin = _path(str(path)), pinned_sha(sha256)
        self.verify = verify_exclusion
        row = protected_record(self.path)
        separate = type(row) is dict and row.get('schema') == 'uif.foo-isolated-readers/3'
        split = separate or type(row) is dict and row.get('schema') == 'uif.foo-isolated-readers/2'
        isolated = split or type(row) is dict and row.get('schema') == 'uif.foo-isolated-readers/1'
        pins = (*_PINS, 'owner_release_binding_sha256') if split else _PINS
        require(type(row) is dict and digest(row) == self.pin and callable(self.verify)
                and set(row) == ({'delivery_installer_unit'} if separate else set()) | (
                                 {'isolated_direction'} if isolated else set()) | {'schema', *pins, 'native_uid', 'native_socket', 'probe_socket',
                                 'probe_unit', 'installer_unit', 'destination', 'accounting_path',
                                 'writer_directory', 'writer_device', 'writer_inode'}
                and (row['isolated_direction'] in ('forward', 'rollback') if isolated
                     else row['schema'] == 'uif.foo-held-readers/2')
                and type(row['native_uid']) is int and 0 < row['native_uid'] < 2**32-1,
                'foo_held_transport_enrollment')
        for key in pins:
            pinned_sha(row[key])
        require(not split or row['owner_release_binding_sha256'] != row['release_sha256'],
                'foo_held_transport_release_scope')
        dest = row['destination']
        require(type(dest) is dict and set(dest) == {f.name for f in fields(FooSelectedDestination)}
                and dest['repository'] == 'maldous/uif', 'foo_held_transport_destination')
        self.destination = FooSelectedDestination(**{k: v if k in ('repository','unit') else _path(v)
                                                     for k, v in dest.items()})
        self.units = (dest['unit'], row['probe_unit'], row['installer_unit'])
        if separate:
            from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity
            bind_control_systemd_identity(row['delivery_installer_unit'])
            require(row['delivery_installer_unit'] not in self.units,
                    'foo_held_transport_delivery_installer')
        self.observe = _bind_identity_batch(self.units, 3)
        self.uids = (row['native_uid'], 0, 0)
        self.endpoints = tuple(_path(row[k]) for k in ('native_socket','probe_socket'))
        self.accounting = _path(row['accounting_path'])
        require(len(set(self.units)) == 3 and len(set(self.endpoints)) == 2, 'foo_held_transport_roles')
        self.barrier = WriterBarrier(_path(row['writer_directory']), row['writer_device'],
            row['writer_inode'], row['installation_sha256'], row['operation_sha256'])
        self.row = row

    def matches_delivery(self, native_unit, probe_unit, installer_unit, control_unit):
        # Bootstrap verification must survive replacement of the ordinary
        # installer. Both identities are independently pinned by the owners.
        return (self.units[:2] == (native_unit, probe_unit)
                and self.row.get('delivery_installer_unit', self.units[2]) == installer_unit
                and control_unit not in (*self.units, installer_unit))

    def current(self, role):
        require(digest(self.row) == self.pin and digest(protected_record(self.path)) == self.pin
                and self.verify() is True, 'foo_held_transport_exclusion')
        selected = self.observe()
        require(all(type(peer) is ControlProcessIdentity for peer in selected)
                and len({p.pid for p in selected}) == len({p.invocation for p in selected}) == 3
                and selected[role].pid == os.getpid() and os.getresuid() == (self.uids[role],)*3,
                'foo_held_transport_owner')
        return selected

    def _authenticate(self, conn, role, remote, expected):
        require(conn.family == socket.AF_UNIX and conn.type == socket.SOCK_STREAM
                and _peer(conn, self.uids[remote], lambda: expected[remote]) == expected[remote]
                and self.current(role) == expected, 'foo_held_transport_identity')

    def _request(self, role, cohort, nonce):
        return dict(schema=(_NATIVE, _PROBE)[role], binding_sha256=self.pin,
                    operation_sha256=self.row['operation_sha256'], nonce=pinned_sha(nonce),
                    owners=[asdict(p) for p in cohort])

    def serve(self, role, conn, raw, observe):
        started = monotonic()
        server = ('native', 'probe')[role]
        verified = False
        terminal = False
        try:
            cohort = self.current(role)
            self._authenticate(conn, role, role+1, cohort)
            try:
                request = decode(raw, limit=4096)
            except Hold as exc:
                _held_read_event(server, 'invalid_response', 'response_encoding', started, error=exc)
                terminal = True
                raise
            try:
                require(type(request) is dict
                        and raw == wire(self._request(role, cohort, request.get('nonce'))),
                        'foo_held_transport_request')
            except Hold as exc:
                _held_read_event(server, 'invalid_response', 'response_encoding', started, error=exc)
                terminal = True
                raise
            # Only a canonical, identity-authenticated request may become a
            # correlation digest.  The nested Probe->Native read retains it
            # as a parent rather than claiming its distinct nonce is equal.
            verified = True
            with held_read_parent(sha256(raw).hexdigest()):
                result = observe(cohort[0])
            response = wire(dict(schema=request['schema'], request_sha256=digest(request), result=result))
            require(len(response) <= _LIMIT, 'foo_held_transport_size')
            self._authenticate(conn, role, role+1, cohort)
        except Hold as exc:
            if not terminal:
                _held_read_event(server, 'hold', exc.args[0] if len(exc.args) == 1 else '', started,
                                 raw=raw if verified else None, error=exc)
            raise
        except (socket.timeout, TimeoutError) as exc:
            _held_read_event(server, 'timeout', 'reader_timeout', started,
                             raw=raw if verified else None, error=exc)
            raise
        except OSError as exc:
            _held_read_event(server, 'unavailable', 'reader_unavailable', started,
                             raw=raw if verified else None, error=exc)
            raise
        _held_read_event(server, 'authenticated', 'response_verified', started, raw=raw)
        return response

    def read(self, role):
        cohort = self.current(role+1)
        request = self._request(role, cohort, secrets.token_hex(32))
        request_raw = wire(request)
        started = monotonic()
        sender = ('probe', 'installer')[role]
        terminal = False

        def observed(outcome, reason, error):
            nonlocal terminal
            terminal = terminal or outcome in ('eof', 'unavailable')
            _held_read_event(sender, outcome, reason, started, raw=request_raw, error=error)

        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                _connect_until_ready(conn, self.endpoints[role],
                                     lambda: require(self.current(role+1) == cohort,
                                                     'foo_held_transport_identity'))
                self._authenticate(conn, role+1, role, cohort)
                try:
                    # The request is small and immutable. Once connected, only
                    # the reply path owns liveness ticks; do not turn a delayed
                    # same-original send into an elapsed outcome.
                    conn.settimeout(None)
                    conn.sendall(request_raw)
                    conn.shutdown(socket.SHUT_WR)
                    raw = _read_reply(conn, limit=_LIMIT,
                                      pending=lambda: self._authenticate(conn, role+1, role, cohort),
                                      observe=observed)
                except OSError as exc:
                    if not terminal:
                        timed = isinstance(exc, TimeoutError)
                        observed('timeout' if timed else 'unavailable',
                                 'reader_timeout' if timed else 'reader_unavailable', exc)
                    raise Hold('foo_held_transport_unresolved') from exc
                require(type(raw) is bytes and raw, 'foo_held_transport_unresolved')
                self._authenticate(conn, role+1, role, cohort)
            try:
                reply = decode(raw, limit=_LIMIT)
            except Hold as exc:
                _held_read_event(sender, 'invalid_response', 'response_encoding', started,
                                 raw=request_raw, error=exc)
                terminal = True
                raise
            try:
                require(set(reply) == {'schema','request_sha256','result'} and raw == wire(reply)
                        and reply['schema'] == request['schema'] and reply['request_sha256'] == digest(request)
                        and type(reply['result']) is dict and set(reply['result']) == {'activity','failed','retrying'},
                        'foo_held_transport_response')
            except Hold as exc:
                _held_read_event(sender, 'invalid_response', 'response_encoding', started,
                                 raw=request_raw, error=exc)
                terminal = True
                raise
        except Hold as exc:
            if not terminal:
                _held_read_event(sender, 'hold', exc.args[0] if len(exc.args) == 1 else '', started,
                                 raw=request_raw, error=exc)
            raise
        except (socket.timeout, TimeoutError) as exc:
            _held_read_event(sender, 'timeout', 'reader_timeout', started, raw=request_raw, error=exc)
            raise
        except OSError as exc:
            _held_read_event(sender, 'unavailable', 'reader_unavailable', started,
                             raw=request_raw, error=exc)
            raise
        _held_read_event(sender, 'authenticated', 'response_verified', started, raw=request_raw)
        return cohort[0], reply['result']


def _failed_row(failed):
    if type(failed) is InertUnavailableHold:
        return decode(encode_inert_hold(failed))['hold']
    require(type(failed) is HeldNativeFailedCheckpoint, 'foo_held_capture_type')
    return failed.row


def _capture(row, direction=None):
    failed = (HeldNativeFailedCheckpoint(row['failed']) if direction is None else
              parse_inert_original(wire(dict(schema='uif.isolated-failed-original/1',
                  hold=row['failed'])), direction=direction))
    subject = _failed_row(failed)
    retries = row['retrying']
    require(subject['issue_identifier'].startswith('UIF-') and type(retries) is list and retries,
            'foo_held_transport_capture')
    for item in retries:
        require(type(item) is dict and set(item) == {'issue_id','issue_identifier','attempt','error',
                'state_name','status','session_id'} and item['error'] == 'paused'
                and all(item[k] is None for k in ('state_name','status','session_id')),
                'foo_held_transport_retries')
        HeldRetry(item['issue_id'], item['issue_identifier'], item['attempt'])
        require(item['issue_identifier'].startswith('UIF-'), 'foo_held_transport_retries')
    require([r['issue_id'] for r in retries] == sorted({r['issue_id'] for r in retries})
            and all(len({r[k] for r in retries + [subject]}) == len(retries)+1
                    for k in ('issue_id','issue_identifier')), 'foo_held_transport_overlap')
    return failed, tuple(retries)


class HeldNativePort:
    def __init__(self, binding, *, read_custody, resume_handoff=None):
        require(type(binding) is HeldReadBinding, 'foo_held_native_binding')
        self.binding = binding
        self.resume_handoff = resume_handoff
        if resume_handoff is not None:
            self._resume_enrolled()
        self.bridge = HeldNativeLoop(destination=binding.destination,
            installation_sha256=binding.row['installation_sha256'], operation_sha256=binding.row['operation_sha256'],
            selection_sha256=binding.row['selection_sha256'], verify_exclusion=binding.verify,
            read_custody=read_custody, isolated_direction=binding.row.get('isolated_direction'),
            resume_handoff=resume_handoff)

    def _resume_enrolled(self):
        from .stokowski_foo_isolation_resume_owner import _enrollment
        b, handoff = self.binding, self.resume_handoff
        require(type(handoff) is NativeResumeHandoff
                and b.row.get('schema') == 'uif.foo-isolated-readers/3'
                and b.row.get('isolated_direction') == 'forward'
                and b.pin == handoff.binding_sha256 == digest(b.row)
                and digest(protected_record(b.path)) == b.pin
                and b.row['operation_sha256'] == handoff.intent.operation_sha256
                and b.row['installation_sha256'] == handoff.intent.installation_sha256
                and b.row['release_sha256'] == handoff.intent.successor_release_sha256,
                'foo_held_resume_enrollment')
        profile = _enrollment(handoff.enrollment_path,handoff.enrollment_sha256,
                              handoff.intent,handoff.manifest_sha256)
        require(profile['native_uid'] == b.uids[0] and profile['native_unit'] == b.units[0]
                and profile['installer_unit'] == b.units[2]
                and b.row['delivery_installer_unit'] != profile['installer_unit']
                and profile['selection_sha256'] == b.row['selection_sha256']
                and tuple(profile['projects']) == handoff.projects,
                'foo_held_resume_enrollment')
        return profile

    def check_roles(self, *, config, native_unit, probe_unit, installer_unit):
        b = self.binding
        require(b.barrier == config.writer_barrier and b.matches_delivery(
                    native_unit, probe_unit, installer_unit, config.control_unit)
                and b.row['installation_sha256'] == config.installation_sha256
                and b.endpoints[0] == config.native_workspace_endpoint.path
                and b.uids[0] == config.native_workspace_endpoint.uid, 'foo_held_native_roles')

    def install(self, manager_type):
        self.bridge.install(manager_type)

    def ingress(self, peer, raw, record):
        if (self.resume_handoff is not None and type(record) is dict
                and record.get('schema') == 'uif.foo-isolation-native-resume/1'):
            self._resume_enrolled()
            return self.bridge.resume_ingress(peer,raw,record)
        if type(record) is not dict or record.get('schema') != _NATIVE:
            return False

        def observe(native):
            sample, failed, retries = self.bridge.read()
            require(sample.native == native and sample.release_sha256 == self.binding.row['release_sha256'],
                    'foo_held_native_changed')
            return dict(activity=asdict(sample), failed=_failed_row(failed), retrying=list(retries))

        with peer:
            reply = self.binding.serve(0, peer, raw, observe)
            peer.sendall(reply)
        return True


def _activity(row, cls):
    require(type(row) is dict and set(row) == {f.name for f in fields(cls)}
            and type(row['paused_projects']) is list, 'foo_held_transport_activity')
    data = dict(row, paused_projects=tuple(row['paused_projects']))
    if cls is NativeHeldActivity:
        value = data['native']
        require(type(value) is dict and set(value) == {'pid','invocation'}, 'foo_held_transport_native')
        data['native'] = ControlProcessIdentity(**value)
    else:
        require(data['reservations'] == [], 'foo_held_transport_reservations')
        data['reservations'] = ()
    return cls(**data)


def bind_held_probe_read(binding):
    """The same Probe process brackets the complete Native read in Accounting."""
    require(type(binding) is HeldReadBinding, 'foo_held_probe_binding')
    row = binding.row
    trace = bind_foo_accounted_read_trace(enrollment_path=binding.accounting,
        enrollment_sha256=row['accounting_sha256'], destination=binding.destination, include_coverage=True)

    def observe(native):
        originals = {}

        def read_native():
            selected, result = binding.read(0)
            failed, retries = _capture(result, binding.row.get('isolated_direction'))
            sample = _activity(result['activity'], NativeHeldActivity)
            require(sample.native == selected == native and sample.capture_sha256 is None,
                    'foo_held_probe_native')
            originals.update(failed=_failed_row(failed), retrying=retries)
            return replace(sample, capture_sha256=digest(originals))

        activity = _refresh_one_stale(bind_foo_held_activity_readback(**{k: row[k] for k in (
            'installation_sha256','operation_sha256','release_sha256','deployment_sha256','continuation_sha256')},
            read_native_activity=read_native, observe_accounted_trace=trace,
            verify_installer_exclusion=binding.verify))
        return dict(activity=asdict(activity), **originals)

    return lambda connection, request: binding.serve(1, connection, request, observe)


@dataclass(frozen=True)
class HeldObservation:
    activity: HeldReadback
    failed: HeldNativeFailedCheckpoint | InertUnavailableHold
    retrying: tuple[dict, ...]


def bind_installer_held_read(binding):
    """A single read, including recovery originals. Never persists or retries."""
    require(type(binding) is HeldReadBinding, 'foo_held_installer_read_binding')

    def read():
        # The old age check turned an otherwise authenticated, unchanged read
        # into a refusal merely because a peer spent longer than five seconds
        # serving it.  Bracket this one request with the installed owner's
        # identity cohort instead.  ``HeldReadBinding.read`` authenticates the
        # Native/Probe exchange; these two local reads establish that its
        # selected Probe was current both before and after that exchange.
        # Nothing is retried, persisted, or inferred from elapsed time.
        before = binding.current(2)
        selected, result = binding.read(1)
        failed, retries = _capture(result, binding.row.get('isolated_direction'))
        activity = _activity(result['activity'], HeldReadback)
        require(activity.invocation == selected.invocation
                and activity.installation_sha256 == binding.row['installation_sha256']
                and activity.release_sha256 == binding.row['release_sha256']
                and activity.accounting_epoch is not None and activity.settlements_sha256 is not None
                and selected == before[0] and before == binding.current(2)
                and 'UIF' in activity.paused_projects and activity.active_workers == activity.active_writes == 0
                and binding.verify() is True, 'foo_held_installer_read_changed')
        return HeldObservation(activity, failed, retries)

    return read


def bind_measured_held_activity(*, intent, startup_owners, bindings):
    """Make the coupled installer's read_activity port across all three selections."""
    from .stokowski_foo_held_cutover import HeldOverlayIntent
    from .stokowski_foo_held_startup import HeldStartupOwners, _binding

    require(type(intent) is HeldOverlayIntent and type(startup_owners) is HeldStartupOwners
            and type(bindings) is tuple and len(bindings) == 3
            and all(type(b) is HeldReadBinding and b.row['operation_sha256'] == intent.operation_sha256
                    and b.row['installation_sha256'] == intent.installation_sha256
                    and 'isolated_direction' not in b.row
                    and b.destination == bindings[0].destination and b.units == bindings[0].units
                    and b.uids == bindings[0].uids and type(b.barrier) is WriterBarrier
                    and b.barrier == bindings[0].barrier for b in bindings)
            and {b.row['release_sha256'] for b in bindings} == {intent.predecessor_release_sha256,
                intent.successor_release_sha256, intent.inverse_release}
            and len({b.row['selection_sha256'] for b in bindings}) == 3, 'foo_held_measured_directions')
    readers = {b.row['selection_sha256']: bind_installer_held_read(b) for b in bindings}
    selection = bindings[0].destination.selection_path

    def read_activity():
        before = digest(protected_record(selection))
        require(before in readers, 'foo_held_measured_selection')
        original, _ = _binding(startup_owners.checkpoint_path, startup_owners.checkpoint_sha256)
        require(original['operation_sha256'] == intent.operation_sha256
                and original['predecessor_invocation'] == intent.predecessor_invocation
                and original['native_unit'] == bindings[0].units[0]
                and original['native_uid'] == bindings[0].uids[0]
                and original['installer_unit'] == bindings[0].units[2], 'foo_held_measured_operation')
        observed = readers[before]()
        require(digest([observed.failed.row]) == original['failed_sha256']
                and digest(observed.retrying) == original['retrying_sha256']
                and observed.activity.settlements_sha256 == original['settlements_sha256']
                and digest(protected_record(selection)) == before
                and digest(protected_record(startup_owners.checkpoint_path)) == startup_owners.checkpoint_sha256,
                'foo_held_measured_original')
        return observed.activity

    return read_activity
