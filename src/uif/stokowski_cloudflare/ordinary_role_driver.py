"""Drive the enrolled host assembly without combining ownership lanes."""
from queue import SimpleQueue
from threading import Event, Thread

from ..handoff_store import Hold, require
from .ordinary_completion_recovery import CompletionRecoveryPage
from .ordinary_role_assembly import activate_enrolled_assembly, load_enrolled_assembly

_ACCEPT_WAIT = 0.25


def drive_enrolled_role(*, manifest, manifest_sha256, make_ports, stop, recovery_interval,
                        on_bound, on_hold):
    """Entrypoint for the installed, reviewed role wrapper.

    The host wrapper supplies its fixed authenticated adapters, existing stop
    lifecycle and approved tick cadence. Socket/clock activity is not evidence
    of authority, delivery or a verdict. Each listener runs independently so
    a review can await a receipt without preventing its other inlet from
    receiving that receipt.
    """
    require(isinstance(stop, Event) and callable(on_bound) and callable(on_hold)
            and type(recovery_interval) is int and 1 <= recovery_interval <= 3600,
            'ordinary_role_driver_binding')
    assembly = load_enrolled_assembly(manifest, expected_sha256=manifest_sha256)
    failures = SimpleQueue()

    def run_lane(callback):
        try:
            callback()
        except Exception as exc:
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
                try:
                    handler(connection)
                except (Hold, OSError):
                    # The exact original, rather than the notification, provides
                    # any evidence. One rejected request does not stop its peers.
                    on_hold(lane)

    def recover(tick):
        cursor = None
        while not stop.is_set():
            try:
                page = tick(cursor)
                require(type(page) is CompletionRecoveryPage, 'ordinary_role_driver_recovery_page')
                cursor = page.next_cursor
            except (Hold, OSError):
                # Retry this read page only; enrolled recovery owns effect
                # idempotency. Do not advance a failed cursor or spin on failure.
                on_hold('recovery')
            stop.wait(recovery_interval)

    with activate_enrolled_assembly(assembly, make_ports=make_ports) as (listeners, tick):
        threads = [Thread(target=run_lane, args=(lambda n=name, l=listener, h=handler:serve(n,l,h),),
                          name='ordinary-'+name)
                   for name, (listener,handler) in listeners.items()]
        if tick is not None:
            threads.append(Thread(target=run_lane, args=(lambda:recover(tick),),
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
            for thread in launched:
                thread.join()
        if not failures.empty():
            raise failures.get()
