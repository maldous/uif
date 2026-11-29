from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from uif.handoff_store import Hold, wire
from uif.morgan_owner_start import MorganStartOriginal, reconcile_hosted_start


class MorganOwnerStartTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.original = MorganStartOriginal("a" * 64, "b" * 64, "fixture-grant",
                                            "c" * 64, "fixture-morgan", "fixture-task")
        self.admitted_id = self.original.dispatch_id

    def run_start(self, observe, *, admitted=None, submit=None):
        return reconcile_hosted_start(self.admitted_id, original_directory=self.directory,
                                      observe_original=observe, admitted_original=admitted,
                                      submit_original=submit)

    def test_single_writer_submits_and_returns_the_ports_receipt(self):
        started = object()
        observed = object()
        submitted = []
        readiness = Barrier(2)

        def submit(original):
            self.assertEqual((self.directory / (self.admitted_id + ".morgan-hosted-start")).read_bytes(),
                             wire(asdict(self.original)))
            submitted.append(original)
            return started

        def observe(original):
            self.assertEqual(original, self.original)
            return observed

        def execute():
            readiness.wait(timeout=5)
            return self.run_start(observe, admitted=self.original, submit=submit)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(execute)
            second = pool.submit(execute)
            self.assertCountEqual([first.result(timeout=5), second.result(timeout=5)], [started, observed])
        self.assertEqual(submitted, [self.original])

    def test_unknown_and_replacement_only_observe_same_original(self):
        events = []

        def submit(original):
            events.append(("submit", original.start_id))
            raise TimeoutError()

        def missing(original):
            events.append(("observe", original.start_id))
            return None

        with self.assertRaisesRegex(Hold, "^morgan_hosted_start_unknown$"):
            self.run_start(missing, admitted=self.original, submit=submit)
        verified = object()

        def observe(original):
            events.append(("observe", original.start_id))
            return verified

        self.assertIs(self.run_start(observe), verified)
        self.assertEqual(events, [(mode, self.original.start_id)
                                  for mode in ("submit", "observe", "observe")])

    def test_interrupted_writer_and_changed_target_cannot_reopen_submit(self):
        def interrupted(original):
            raise SystemExit(17)

        with self.assertRaises(SystemExit):
            self.run_start(lambda _: None, admitted=self.original, submit=interrupted)

        def forbidden(original):
            self.fail("must not submit or observe a changed original")

        with self.assertRaisesRegex(Hold, "^morgan_hosted_original_binding$"):
            self.run_start(forbidden, admitted=replace(self.original, target_task_id="another-task"),
                           submit=forbidden)
        with self.assertRaisesRegex(Hold, "^morgan_hosted_start_unknown$"):
            self.run_start(lambda _: None, admitted=self.original, submit=forbidden)

    def test_replacement_without_retained_original_holds_without_any_call(self):
        def forbidden(original):
            self.fail("there is no exact original to observe")

        with self.assertRaisesRegex(Hold, "^morgan_hosted_original_unavailable$"):
            self.run_start(forbidden)
        self.assertEqual(list(self.directory.iterdir()), [])
