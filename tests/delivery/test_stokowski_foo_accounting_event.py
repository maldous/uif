"""The accounting owner must wait for evidence, not an elapsed budget."""
from dataclasses import asdict
import os
from time import monotonic_ns
import threading
import unittest
from unittest.mock import patch

from uif.handoff_store import Hold
from uif.stokowski_foo_accounting_owner import (
    COVERAGE, FooAccountingOwner, INGEST, SNAPSHOT, _startup_sha256,
)
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity as Identity


class AccountingEventTests(unittest.TestCase):
    def setUp(self):
        self.owner, self.native, self.probe, self.feed = (
            Identity(os.getpid(), "a" * 32), Identity(2, "b" * 32),
            Identity(3, "c" * 32), Identity(4, "d" * 32))
        self.service = FooAccountingOwner(owner=lambda: self.owner, native=lambda: self.native,
            probe=lambda: self.probe, feed=lambda: self.feed, probe_uid=9, feed_uid=8,
            check_enrollment=lambda: None)
        self.service.generation = (self.owner, self.native, self.probe, self.feed)

    def _request(self, barrier):
        return dict(schema=SNAPSHOT, nonce="e" * 32, phase="before", continuation_sha256="1" * 64,
            deployment_sha256="2" * 64, selected=asdict(self.native), probe_pid=self.probe.pid,
            through_ns=barrier)

    def _row(self, subject, selected, through):
        return {"through_ns": through, "coverage_start_ns": 1, "selected": asdict(selected),
                "_feed": asdict(self.feed), "lost_events": 0, "pending_model_calls": 0,
                "pending_live_effects": 0, "startup_sha256": subject * 64,
                "model_calls": 0, "live_effects": 0}

    def _packet(self, subject, selected, started):
        return dict(schema=INGEST, subject=subject, selected=asdict(selected), sequence=1,
            coverage=COVERAGE, coverage_start_ns=started, from_ns=started, through_ns=started,
            startup_sha256=_startup_sha256(subject, selected, started), lost_events=0,
            model_calls=0, live_effects=0, pending_model_calls=0, pending_live_effects=0)

    def test_late_watermark_requires_an_explicit_cancellation_signal(self):
        now = monotonic_ns()
        self.service.rows = {"native": self._row("n", self.native, now - 1),
                             "probe": self._row("p", self.probe, now - 1)}
        with self.assertRaisesRegex(Hold, "accounting_snapshot_cancelled"):
            self.service.snapshot(self._request(now), (self.probe.pid, 9), cancelled=lambda: True)

    def test_delayed_feed_progress_qualifies_the_original_barrier(self):
        barrier = monotonic_ns()
        self.service.rows = {"native": self._row("n", self.native, barrier - 1),
                             "probe": self._row("p", self.probe, barrier - 1)}
        entered, outcome = threading.Event(), []
        original_wait = self.service.progress.wait

        def waited(*args, **kwargs):
            entered.set()
            return original_wait(*args, **kwargs)

        with patch.object(self.service.progress, "wait", side_effect=waited):
            worker = threading.Thread(target=lambda: outcome.append(
                self.service.snapshot(self._request(barrier), (self.probe.pid, 9))))
            worker.start()
            self.assertTrue(entered.wait(1))
            with self.service.lock:
                for row in self.service.rows.values():
                    row["through_ns"] = barrier
                self.service.progress.notify_all()
            worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertEqual(outcome[0]["covered_through_ns"], barrier)

    def test_generation_change_refuses_a_waiting_original_barrier(self):
        barrier = monotonic_ns()
        self.service.rows = {"native": self._row("n", self.native, barrier - 1),
                             "probe": self._row("p", self.probe, barrier - 1)}
        entered, outcome = threading.Event(), []
        original_wait = self.service.progress.wait

        def waited(*args, **kwargs):
            entered.set()
            return original_wait(*args, **kwargs)

        def request():
            try:
                self.service.snapshot(self._request(barrier), (self.probe.pid, 9))
            except Exception as exc:
                outcome.append(exc)

        with patch.object(self.service.progress, "wait", side_effect=waited):
            worker = threading.Thread(target=request)
            worker.start()
            self.assertTrue(entered.wait(1))
            with self.service.lock:
                self.service.generation = None
                self.service.progress.notify_all()
            worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertIsInstance(outcome[0], Hold)
        self.assertEqual(str(outcome[0]), "accounting_incomplete_coverage")

    def test_one_authenticated_replacement_stream_wakes_and_refuses_old_wait(self):
        barrier = monotonic_ns()
        self.service.rows = {"native": self._row("n", self.native, barrier - 1),
                             "probe": self._row("p", self.probe, barrier - 1)}
        entered, outcome = threading.Event(), []
        original_wait = self.service.progress.wait

        def waited(*args, **kwargs):
            entered.set()
            return original_wait(*args, **kwargs)

        def request():
            try:
                self.service.snapshot(self._request(barrier), (self.probe.pid, 9))
            except Exception as exc:
                outcome.append(exc)

        with patch.object(self.service.progress, "wait", side_effect=waited):
            worker = threading.Thread(target=request)
            worker.start()
            self.assertTrue(entered.wait(1))
            self.feed = Identity(5, "d" * 32)
            started = monotonic_ns()
            self.service.ingest(self._packet("native", self.native, started), (self.feed.pid, 8))
            worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(outcome), 1)
        self.assertIsInstance(outcome[0], Hold)
        self.assertEqual(str(outcome[0]), "accounting_incomplete_coverage")
        # The last paired generation remains intact until its replacement is
        # also paired.  The pending identity itself is sufficient to make the
        # waiting old snapshot refuse.
        self.assertEqual(self.service.generation,
                         (self.owner, self.native, self.probe, Identity(4, "d" * 32)))
        self.assertEqual(self.service.pending_generation, (self.owner, self.native, self.probe, self.feed))
        self.assertEqual(set(self.service.pending_rows), {"native"})

    def test_waiting_snapshot_wakes_and_refuses_when_launcher_stop_is_notified(self):
        barrier = monotonic_ns()
        self.service.rows = {"native": self._row("n", self.native, barrier - 1),
                             "probe": self._row("p", self.probe, barrier - 1)}
        stopped, entered, outcome = threading.Event(), threading.Event(), []
        original_wait = self.service.progress.wait

        def waited(*args, **kwargs):
            entered.set()
            return original_wait(*args, **kwargs)

        def request():
            try:
                self.service.snapshot(self._request(barrier), (self.probe.pid, 9),
                                      cancelled=stopped.is_set)
            except Exception as exc:
                outcome.append(exc)

        with patch.object(self.service.progress, "wait", side_effect=waited):
            worker = threading.Thread(target=request)
            worker.start()
            self.assertTrue(entered.wait(1))
            stopped.set()
            self.service.cancel_waiters()
            worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(outcome), 1)
        self.assertIsInstance(outcome[0], Hold)
        self.assertEqual(str(outcome[0]), "accounting_snapshot_cancelled")
