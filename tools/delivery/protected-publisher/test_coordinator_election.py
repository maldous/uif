import multiprocessing as mp
from pathlib import Path
import tempfile
import unittest

from coordinator_election import DeliveryScope, Participant
from custody_receiver import Authority, CustodyError, Receiver


SCOPE = DeliveryScope("UIF-1630", "run-0123456789abcdef", "f" * 64)


class Tests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name)

    def test_expires_with_live_owner_and_unknown_original_not_replayed(self):
        ctx = mp.get_context("fork")
        clock = ctx.Value("i", 0)
        live, proceed = ctx.Event(), ctx.Event()
        out = ctx.Queue()
        authority = Authority(self.path, clock=lambda: clock.value, boot_id="fixture-boot")

        original = ("github", "maldous/uif", SCOPE.issue, SCOPE.run, SCOPE.original_digest)

        def watch():
            contender = Participant(authority, ("--issue",), SCOPE, lambda: SCOPE, ttl_seconds=5)
            token = contender.tick()
            def response_lost():
                raise TimeoutError("simulated lost original response")
            try:
                Receiver(authority, token).perform(original, response_lost,
                                                   authorize=contender.authorize)
            except TimeoutError:
                pass
            out.put(token)
            live.set()
            if proceed.wait(5):
                try:
                    with Receiver(authority, token).egress(authorize=contender.authorize):
                        out.put("old unexpectedly allowed")
                except CustodyError:
                    out.put("old fenced")

        process = ctx.Process(target=watch)
        process.start()
        try:
            self.assertTrue(live.wait(3))
            initial = out.get(timeout=3)
            self.assertIsNotNone(initial)
            issue = Participant(authority, ("--issue",), SCOPE, lambda: SCOPE, ttl_seconds=5)
            self.assertIsNone(issue.tick())
            with clock.get_lock():
                clock.value = 5
            token = issue.tick()
            self.assertEqual(token.epoch, initial.epoch + 1)
            self.assertTrue(process.is_alive())
            self.assertFalse(authority.current(initial))
            receiver = Receiver(authority, token)
            def must_not_send():
                self.fail("unknown original replayed")
            self.assertEqual(receiver.inspect(original), "sending")
            self.assertIsNone(receiver.perform(original, must_not_send,
                                               authorize=issue.authorize))
            self.assertEqual(receiver.reconcile(original, lambda actual: actual,
                                                authorize=issue.authorize), original)
            self.assertEqual(receiver.perform(original, must_not_send,
                                              authorize=issue.authorize), original)
            self.assertEqual(issue.scope.original_digest, SCOPE.original_digest)
            proceed.set()
            self.assertEqual(out.get(timeout=3), "old fenced")
        finally:
            proceed.set()
            process.join(3)
            if process.is_alive():
                process.kill()
                process.join()
        self.assertEqual(process.exitcode, 0)

    def test_changed_scope_and_non_native_mode_cannot_take_custody(self):
        authority = Authority(self.path, clock=lambda: 0, boot_id="fixture-boot")
        other = DeliveryScope("UIF-1630", SCOPE.run, "0" * 64)
        issue = Participant(authority, ("--issue",), SCOPE, lambda: other, ttl_seconds=5)
        self.assertIsNone(issue.tick())
        with self.assertRaisesRegex(RuntimeError, "scope changed"):
            issue.authorize()
        for non_writer in (("--elect",), ("--auto",), ()):
            with self.assertRaises(ValueError):
                Participant(authority, non_writer, SCOPE, lambda: SCOPE, ttl_seconds=5)

    def test_clean_native_invocation_can_transfer_without_ttl_delay(self):
        authority = Authority(self.path, clock=lambda: 0, boot_id="fixture-boot")
        first = Participant(authority, ("--issue",), SCOPE, lambda: SCOPE, ttl_seconds=5)
        second = Participant(authority, ("--issue",), SCOPE, lambda: SCOPE, ttl_seconds=5)
        old = first.tick()
        self.assertIsNone(second.tick())
        first.close()
        new = second.tick()
        self.assertEqual(new.epoch, old.epoch + 1)
        self.assertFalse(authority.current(old))
