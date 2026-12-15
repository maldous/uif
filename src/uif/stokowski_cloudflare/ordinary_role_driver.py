"""Drive the enrolled host assembly without combining ownership lanes."""
import json
import logging
from queue import Empty, Full, Queue, SimpleQueue
import re
import socket
from threading import Event, Lock, Thread
from time import monotonic

from ..handoff_store import Hold, decode, require
from ..stokowski_diagnostics import record_diagnostic
from .ordinary_completion_recovery import CompletionRecoveryPage
from .ordinary_owner_transport import _peer_equals
from .ordinary_role_assembly import activate_enrolled_assembly, load_enrolled_assembly

_ACCEPT_WAIT = 0.25
# The existing outer workspace ingress reads at this exact cap before it calls
# root_publisher_evidence/held_native.ingress.  The resume receiver's larger
# internal cap is not reachable on this path.
_PAUSE_REQUEST_LIMIT = 8192
_PAUSE_SCHEMA = 'uif.foo-isolation-native-resume/1'
_LANE = re.compile(r'[a-z][a-z0-9-]{0,63}\Z')
_LOG = logging.getLogger('uif.native.handoff.context')
_PAUSE_PROTOCOL_HOLD_CODES = frozenset({
    # Static refusal classes emitted by the enrolled Native pause receiver.
    # These identify protocol state only; request bytes remain unlogged.
    'observer_reentrant_workspace_read',
    'foo_isolation_pause_changed',
    'foo_isolation_pause_owner',
    'foo_isolation_resume_changed',
    'foo_isolation_resume_disconnected',
    'foo_isolation_resume_loop',
    'foo_isolation_resume_request',
    'foo_isolation_resume_size',
})
_LISTENER_HOLD_CODES = frozenset({
    # Workspace-read's established protocol refusals.
    'ordinary_workspace_transport_binding',
    'ordinary_workspace_transport_disposition',
    'ordinary_workspace_transport_eof',
    'ordinary_workspace_transport_receipt',
    'ordinary_workspace_transport_request',
    'ordinary_workspace_transport_role',
    'ordinary_workspace_transport_scope',
    'ordinary_workspace_transport_size',
    # The bounded common owner transport used by every ordinary handoff.
    'ordinary_owner_transport_bytes',
    'ordinary_owner_transport_no_receipt',
    'ordinary_owner_transport_peer',
    'ordinary_owner_transport_request',
    'ordinary_owner_transport_scope',
    'ordinary_owner_transport_size',
    'ordinary_owner_transport_socket',
    'ordinary_owner_transport_timeout',
})
_LISTENER_HOLD_CODES |= _PAUSE_PROTOCOL_HOLD_CODES
_LISTENER_CONTEXT_REASONS = _LISTENER_HOLD_CODES | frozenset({
    'ordinary_listener_hold',
    'ordinary_listener_unavailable',
})


def _handoff_diagnostic(outcome, reason, started):
    """Bounded hold evidence that cannot affect the enrolled role."""
    try:
        record_diagnostic("ordinary", "handoff", outcome, reason, started)
    except Exception:
        pass


def _listener_context(*, lane, outcome, reason, started):
    """Emit static listener context without changing an authenticated result."""
    try:
        if (_LANE.fullmatch(lane) is None
                or outcome not in {'hold', 'unavailable'}
                or reason not in _LISTENER_CONTEXT_REASONS):
            return
        _LOG.info('%s', json.dumps({
            'event': 'ordinary_listener_context', 'role': 'ordinary', 'kind': lane,
            'outcome': outcome, 'reason': reason,
            'elapsed_ms': min(2147483647, max(0, round((monotonic() - started) * 1000))),
        }, sort_keys=True, separators=(',', ':')))
    except Exception:
        pass


def _listener_refusal_reason(exception):
    """Return one audited Hold code, never an exception message."""
    if isinstance(exception, Hold):
        code = str(exception)
        if code in _LISTENER_HOLD_CODES:
            return code
    return 'ordinary_listener_hold'


def _is_native_pause(raw):
    """Recognize only the extant read-only pause action before dispatch.

    This is deliberately not an authorization check.  The existing Native
    ingress receives the original bytes and performs all of its enrollment,
    peer, claim and terminal-receipt validation.  ``event_protocol`` is not a
    discriminator: older enrolled clients legitimately omit it.
    """
    try:
        record = decode(raw, limit=_PAUSE_REQUEST_LIMIT)
    except (Hold, TypeError, ValueError):
        return False
    return (type(record) is dict
            and record.get('schema') == _PAUSE_SCHEMA
            and record.get('action') == 'pauses')


class _BufferedConnection:
    """Replay a preclassified request to the unchanged socket handler."""

    def __init__(self, connection, raw):
        self._connection = connection
        self._raw = raw

    def recv(self, size, flags=0):
        if self._raw:
            chunk, self._raw = self._raw[:size], self._raw[size:]
            return chunk
        return self._connection.recv(size, flags)

    def __enter__(self):
        self._connection.__enter__()
        return self

    def __exit__(self, *args):
        return self._connection.__exit__(*args)

    def __getattr__(self, name):
        return getattr(self._connection, name)


def _read_request(connection, stop):
    """Read a bounded ingress request; idle is not a refusal or replay cue.

    The request has not reached an owner yet.  A quiet peer therefore remains
    pending in an ingress lane while the accept loop and independent pause
    lane continue.  EOF is returned to the unchanged owner handler; shutdown
    returns ``None`` so the caller only closes the connection.
    """
    output = bytearray()
    while len(output) <= _PAUSE_REQUEST_LIMIT:
        connection.settimeout(_ACCEPT_WAIT)
        try:
            chunk = connection.recv(min(4096, _PAUSE_REQUEST_LIMIT + 1 - len(output)))
        except socket.timeout:
            if stop.is_set():
                return None
            continue
        if not chunk:
            return bytes(output)
        output.extend(chunk)
    raise Hold('ordinary_owner_transport_size')


def drive_enrolled_role(*, manifest, manifest_sha256, make_ports, stop, recovery_interval,
                        on_bound, on_hold, on_failure=None):
    """Entrypoint for the installed, reviewed role wrapper.

    The host wrapper supplies its fixed authenticated adapters, existing stop
    lifecycle and approved tick cadence. Socket/clock activity is not evidence
    of authority, delivery or a verdict. Each listener runs independently so
    a review can await a receipt without preventing its other inlet from
    receiving that receipt.
    """
    require(isinstance(stop, Event) and callable(on_bound) and callable(on_hold)
            and (on_failure is None or callable(on_failure))
            and type(recovery_interval) is int and 1 <= recovery_interval <= 3600,
            'ordinary_role_driver_binding')
    if on_failure is None:
        on_failure = lambda _lane, _exception_type: None
    assembly = load_enrolled_assembly(manifest, expected_sha256=manifest_sha256)
    failures = SimpleQueue()

    def run_lane(lane, callback):
        try:
            callback()
        except Exception as exc:
            # Keep diagnostics bounded to the static listener lane and Python
            # exception class. Request bytes and exception messages can carry
            # protected issue, authority, workspace, or credential context.
            try:
                on_failure(lane, type(exc).__name__)
            except Exception:
                # Reporting cannot replace the original listener failure.
                pass
            failures.put(exc)
            stop.set()

    def serve(lane, listener, handler):
        listener.settimeout(_ACCEPT_WAIT)

        def report(exception, started):
            if isinstance(exception, Hold):
                _handoff_diagnostic("hold", "ordinary_listener_hold", started)
                _listener_context(lane=lane, outcome="hold",
                                  reason=_listener_refusal_reason(exception), started=started)
                on_hold(lane)
                return True
            if isinstance(exception, OSError):
                _handoff_diagnostic("unavailable", "ordinary_listener_unavailable", started)
                _listener_context(lane=lane, outcome="unavailable", reason="ordinary_listener_unavailable", started=started)
                on_hold(lane)
                return True
            return False

        def call(connection, raw=None):
            started = monotonic()
            try:
                # The handler remains responsible for its established socket
                # protocol; only the already-read bytes are replayed.
                target = connection if raw is None else _BufferedConnection(connection, raw)
                handler(target)
            except Exception as exc:
                if not report(exc, started):
                    raise
            finally:
                if raw is not None:
                    connection.close()

        if lane == 'workspace-read':
            # Core can be synchronously waiting on this listener.  Keep every
            # non-pause request in one lane, while an existing read-only pause
            # request is handled by one separate lane.  Both call the exact
            # existing handler and its full authentication remains unchanged.
            normal, pauses, ingress, faults = (Queue(maxsize=8), Queue(maxsize=8),
                                                Queue(maxsize=8), SimpleQueue())
            done = object()
            reading, reading_lock = set(), Lock()

            def worker(queue):
                try:
                    while True:
                        item = queue.get()
                        if item is done:
                            return
                        if stop.is_set():
                            item[0].close()
                            continue
                        call(*item)
                except BaseException as exc:
                    faults.put(exc)
                    stop.set()

            def enqueue(queue, connection, raw):
                try:
                    queue.put_nowait((connection, raw))
                except Full:
                    connection.close()
                    _handoff_diagnostic("unavailable", "ordinary_listener_unavailable", monotonic())
                    _listener_context(lane=lane, outcome="unavailable",
                                      reason="ordinary_listener_unavailable", started=monotonic())
                    on_hold(lane)

            def read_ingress():
                try:
                    while True:
                        connection = ingress.get()
                        if connection is done:
                            return
                        if stop.is_set():
                            connection.close()
                            continue
                        with reading_lock:
                            reading.add(connection)
                        started = monotonic()
                        try:
                            raw = _read_request(connection, stop)
                        except Exception as exc:
                            connection.close()
                            if not report(exc, started):
                                raise
                            continue
                        finally:
                            with reading_lock:
                                reading.discard(connection)
                        if raw is None or stop.is_set():
                            connection.close()
                            continue
                        queue = normal
                        if _is_native_pause(raw):
                            # The unchanged downstream handler repeats this
                            # check; this only preserves pause-lane isolation.
                            try:
                                _peer_equals(connection, 0)
                            except Exception as exc:
                                connection.close()
                                if not report(exc, monotonic()):
                                    raise
                                continue
                            queue = pauses
                        enqueue(queue, connection, raw)
                except BaseException as exc:
                    faults.put(exc)
                    stop.set()

            workers = [Thread(target=worker, args=(normal,), name='ordinary-workspace-read'),
                       Thread(target=worker, args=(pauses,), name='ordinary-workspace-pauses')]
            readers = [Thread(target=read_ingress, name='ordinary-workspace-ingress-'+str(index))
                       for index in range(2)]
            for worker_thread in workers:
                worker_thread.start()
            for reader_thread in readers:
                reader_thread.start()
            try:
                while not stop.is_set():
                    try:
                        connection, _ = listener.accept()
                    except TimeoutError:
                        continue
                    try:
                        ingress.put_nowait(connection)
                    except Full:
                        connection.close()
                        _handoff_diagnostic("unavailable", "ordinary_listener_unavailable", monotonic())
                        _listener_context(lane=lane, outcome="unavailable",
                                          reason="ordinary_listener_unavailable", started=monotonic())
                        on_hold(lane)
            finally:
                # A worker may have failed while its bounded queue was full.
                # Stop and join ingress before draining downstream queues: an
                # ingress reader must not enqueue after its destination has
                # been drained. Close active/queued ingress sockets so quiet
                # reads cannot delay shutdown.
                stop.set()
                with reading_lock:
                    for connection in tuple(reading):
                        connection.close()
                while True:
                    try:
                        connection = ingress.get_nowait()
                    except Empty:
                        break
                    if connection is not done:
                        connection.close()
                for _ in readers:
                    ingress.put_nowait(done)
                for reader_thread in readers:
                    reader_thread.join()
                # Downstream queues contain (connection, raw) pairs only
                # after every ingress reader has stopped.
                for queue in (normal, pauses):
                    while True:
                        try:
                            queued = queue.get_nowait()
                        except Empty:
                            break
                        if queued is not done:
                            queued[0].close()
                    queue.put_nowait(done)
                for worker_thread in workers:
                    worker_thread.join()
                if not faults.empty():
                    raise faults.get()
            return

        while not stop.is_set():
            try:
                connection, _ = listener.accept()
            except TimeoutError:
                continue
            with connection:
                if stop.is_set():
                    return
                call(connection)

    def recover(tick):
        cursor = None
        wake = getattr(tick, 'wake_event', None)
        next_scan = monotonic()

        def visit(*, wake_only=False):
            nonlocal cursor
            started = monotonic()
            try:
                page = tick(cursor, wake_only=True) if wake_only else tick(cursor)
                require(type(page) is CompletionRecoveryPage, 'ordinary_role_driver_recovery_page')
                if not wake_only:
                    cursor = page.next_cursor
            except Hold:
                # Retry this read page only; enrolled recovery owns effect
                # idempotency. Do not advance a failed cursor or spin on failure.
                _handoff_diagnostic("hold", "ordinary_recovery_hold", started)
                on_hold('recovery')
            except OSError:
                _handoff_diagnostic("unavailable", "ordinary_recovery_unavailable", started)
                on_hold('recovery')

        while not stop.is_set():
            if wake is not None and wake.wait(max(0, next_scan - monotonic())):
                if stop.is_set():
                    return
                wake.clear()
                visit(wake_only=True)
            if wake is None or monotonic() >= next_scan:
                visit()
                next_scan = monotonic() + recovery_interval
            if wake is None:
                stop.wait(recovery_interval)

    with activate_enrolled_assembly(assembly, make_ports=make_ports) as (listeners, tick):
        threads = [Thread(target=run_lane, args=(name,
                          lambda n=name, l=listener, h=handler:serve(n,l,h)),
                          name='ordinary-'+name)
                   for name, (listener,handler) in listeners.items()]
        if tick is not None:
            threads.append(Thread(target=run_lane, args=('recovery', lambda:recover(tick)),
                                  name='ordinary-recovery'))
        launched = []
        try:
            for thread in threads:
                thread.start()
                launched.append(thread)
            on_bound(assembly)
            stop.wait()
        finally:
            stop.set()
            wake = getattr(tick, 'wake_event', None)
            if wake is not None:
                wake.set()
            for thread in launched:
                thread.join()
        if not failures.empty():
            raise failures.get()
