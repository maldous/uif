"""Drive the enrolled host assembly without combining ownership lanes."""
from queue import SimpleQueue
from threading import Event, Thread
from time import monotonic

from ..handoff_store import Hold, require
from ..stokowski_diagnostics import record_diagnostic
from .ordinary_completion_recovery import CompletionRecoveryPage
from .ordinary_role_assembly import activate_enrolled_assembly, load_enrolled_assembly

_ACCEPT_WAIT = 0.25


def _handoff_diagnostic(outcome, reason, started):
    """Bounded hold evidence that cannot affect the enrolled role."""
    try:
        record_diagnostic("ordinary", "handoff", outcome, reason, started)
    except Exception:
        pass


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
        while not stop.is_set():
            try:
                connection, _ = listener.accept()
            except TimeoutError:
                continue
            with connection:
                if stop.is_set():
                    return
                started = monotonic()
                try:
                    handler(connection)
                except Hold:
                    # The exact original, rather than the notification, provides
                    # any evidence. One rejected request does not stop its peers.
                    _handoff_diagnostic("hold", "ordinary_listener_hold", started)
                    on_hold(lane)
                except OSError:
                    _handoff_diagnostic("unavailable", "ordinary_listener_unavailable", started)
                    on_hold(lane)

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
