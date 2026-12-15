"""Drive the enrolled host assembly without combining ownership lanes."""
import json
import logging
from queue import Empty, Full, Queue, SimpleQueue
import re
from threading import Event, Thread
from time import monotonic

from ..handoff_store import Hold, decode, require
from ..stokowski_diagnostics import record_diagnostic
from .ordinary_completion_recovery import CompletionRecoveryPage
from .ordinary_owner_transport import _peer_equals, _read_deadline
from .ordinary_role_assembly import activate_enrolled_assembly, load_enrolled_assembly

_ACCEPT_WAIT = 0.25
# The existing outer workspace ingress reads at this exact cap before it calls
# root_publisher_evidence/held_native.ingress.  The resume receiver's larger
# internal cap is not reachable on this path.
_PAUSE_REQUEST_LIMIT = 8192
_PAUSE_SCHEMA = 'uif.foo-isolation-native-resume/1'
_LANE = re.compile(r'[a-z][a-z0-9-]{0,63}\Z')
_LOG = logging.getLogger('uif.native.handoff.context')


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
                or reason not in {'ordinary_listener_hold', 'ordinary_listener_unavailable'}):
            return
        _LOG.info('%s', json.dumps({
            'event': 'ordinary_listener_context', 'role': 'ordinary', 'kind': lane,
            'outcome': outcome, 'reason': reason,
            'elapsed_ms': min(2147483647, max(0, round((monotonic() - started) * 1000))),
        }, sort_keys=True, separators=(',', ':')))
    except Exception:
        pass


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


def _read_request(connection):
    """Use the pre-existing bounded owner transport read for classification."""
    return _read_deadline(connection, 5, limit=_PAUSE_REQUEST_LIMIT)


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
                _listener_context(lane=lane, outcome="hold", reason="ordinary_listener_hold", started=started)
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
            normal, pauses, faults = Queue(maxsize=8), Queue(maxsize=8), SimpleQueue()
            done = object()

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

            workers = [Thread(target=worker, args=(normal,), name='ordinary-workspace-read'),
                       Thread(target=worker, args=(pauses,), name='ordinary-workspace-pauses')]
            for worker_thread in workers:
                worker_thread.start()
            try:
                while not stop.is_set():
                    try:
                        connection, _ = listener.accept()
                    except TimeoutError:
                        continue
                    try:
                        raw = _read_request(connection)
                    except Exception as exc:
                        connection.close()
                        if not report(exc, monotonic()):
                            raise
                        continue
                    queue = normal
                    if _is_native_pause(raw):
                        # The isolated resume protocol enters this outer
                        # workspace handler from the root installer, not the
                        # ordinary Control uid.  The unchanged handler repeats
                        # this and every deeper entry/receipt check.
                        try:
                            _peer_equals(connection, 0)
                        except Exception as exc:
                            connection.close()
                            if not report(exc, monotonic()):
                                raise
                            continue
                        queue = pauses
                    try:
                        queue.put_nowait((connection, raw))
                    except Full:
                        connection.close()
                        _handoff_diagnostic("unavailable", "ordinary_listener_unavailable", monotonic())
                        _listener_context(lane=lane, outcome="unavailable",
                                          reason="ordinary_listener_unavailable", started=monotonic())
                        on_hold(lane)
            finally:
                # A worker may have failed while its bounded queue was full.
                # Close queued peers first: after stop, no queued request may
                # begin, and a blocking sentinel put would deadlock cleanup.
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
