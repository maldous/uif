"""Bounded operation scheduling within the existing journal owner."""

from concurrent.futures import ThreadPoolExecutor
from copy import copy
import logging
from threading import Event
from time import time

from .capacity import SLOTS
from .engine import continues_window, retry_ready


_TERMINAL = frozenset(("done", "excluded", "canceled"))


class DeliveryPool:
    """One active lane per operation, including its asynchronous build."""

    def __init__(self, engine):
        self.engine = engine
        self.stages = ThreadPoolExecutor(
            max_workers=SLOTS, thread_name_prefix="delivery"
        )
        self.lanes = {}
        self.pending = {}
        self.retiring = {}
        self.revoked = Event()
        self.cursor = None
        self.exit = None
        self.resume_after_scan = False

    def revoke(self):
        # Only the coordinator thread mutates these registries.
        self.revoked.set()
        self.resume_after_scan = True
        for lane in tuple(self.lanes.values()):
            lane.revoke()

    def _advance(self, lane, op):
        try:
            lane.progress([op])
        except SystemExit as exit_request:
            # Propagate the original rollout handoff to the owner thread.
            self.exit = exit_request
            self.engine.stopping.set()
            raise
        except BaseException:
            lane.wave.set()
            raise
        # Progress adapters may supply a reduced projection. An optional
        # diagnostic can only describe a complete terminal operation.
        fields = ("op", "id", "attempt", "stage")
        if op.get("stage") in _TERMINAL and all(field in op for field in fields):
            return {field: op[field] for field in fields}

    def _record_retirement(self, terminal):
        fields = {"terminal_stage": terminal["stage"]}
        if invocation := getattr(self.engine, "invocation", None):
            fields["invocation"] = invocation
        try:
            self.engine.j.event(terminal, stage="lane_retirement", outcome="retired", **fields)
        except Exception as exc:
            # The slot is already free. Diagnostic failure must not stop delivery.
            logging.getLogger(__name__).warning(
                "Lane retirement evidence unconfirmed for %s (%s)",
                terminal["op"], type(exc).__name__,
            )

    def _collect(self):
        for key, future in tuple(self.pending.items()):
            if future.done():
                del self.pending[key]
                lane = self.lanes[key]
                if lane.running is None:
                    del self.lanes[key]
                terminal = future.result()
                if terminal is not None:
                    if lane.running is None:
                        self._record_retirement(terminal)
                    else:
                        # For example, a canceled operation may still be draining its build.
                        self.retiring[key] = terminal

    def tick(self, after_scan=None):
        if self.engine.stopping.is_set():
            return
        try:
            self._collect()
            self.engine.scan(after_scan)
            self._collect()
            # Never reuse a snapshot taken while a prior writer was active.
            active = {op["op"]: op for op in self.engine.j.active() if self.engine.permits(op)}
            if self.resume_after_scan:
                self.revoked = Event()
                self.resume_after_scan = False
            if self.revoked.is_set():
                # A worker failed between collection and the journal read.
                # Its future must be observed before dispatch resumes.
                return
            for key, lane in tuple(self.lanes.items()):
                if key in self.pending:
                    continue
                if key not in active or not continues_window(lane.window, self.engine.window):
                    lane.revoke()
                    if lane.running is None or lane.running[1].done():
                        del self.lanes[key]
                        if terminal := self.retiring.pop(key, None):
                            self._record_retirement(terminal)
                    continue
                self._submit(key, lane, active[key])
            keys = list(active)
            if self.cursor in active:
                start = keys.index(self.cursor) + 1
                keys = keys[start:] + keys[:start]
            for key in keys:
                if len(self.lanes) >= SLOTS or self.engine.stopping.is_set():
                    break
                if key in self.lanes or not retry_ready(self.engine, active[key], time()):
                    continue
                lane = copy(self.engine)
                self.lanes[key] = lane
                self.cursor = key
                self._submit(key, lane, active[key])
        except BaseException:
            self.revoke()
            raise

    def _submit(self, key, lane, op):
        if self.revoked.is_set() or self.engine.stopping.is_set():
            return
        lane.cycle_revoked = False
        lane.wave = self.revoked
        self.pending[key] = self.stages.submit(self._advance, lane, op)

    def close(self):
        self.revoke()
        self.stages.shutdown(wait=True, cancel_futures=True)
